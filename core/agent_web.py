"""Bounded public web access through the Agent tool gateway."""

import asyncio
from html.parser import HTMLParser
import ipaddress
import json
import os
import re
import socket

import httpx

from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor, ToolMode


MAX_BODY = 512 * 1024
MAX_TEXT = 12_000
MAX_REDIRECTS = 4
BRAVE_ENDPOINT = 'https://api.search.brave.com/res/v1/web/search'
_REDIRECTS = {301, 302, 303, 307, 308}
_HTML_HIDDEN = {'script', 'style', 'template', 'noscript', 'svg', 'head'}


def canonical_web_address(url):
    address = httpx.URL(url)
    return str(address.copy_with(fragment=None, raw_path=address.raw_path))


class _PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in _HTML_HIDDEN:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data)


_HEADINGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
_CAPTURE_TAGS = _HEADINGS | {'a'}


class _PageSnapshot(_PageText):
    def __init__(self, url, allowed):
        super().__init__()
        self.url = httpx.URL(url)
        self.allowed = allowed
        self.headings = []
        self.links = []
        self.capture = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if not self.hidden and tag in _CAPTURE_TAGS:
            self.capture.append((tag, dict(attrs).get('href'), len(self.parts)))

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if self.hidden or not self.capture or self.capture[-1][0] != tag:
            return
        _, href, start = self.capture.pop()
        label = ' '.join(' '.join(self.parts[start:]).split())[:240]
        if not label:
            return
        if tag in _HEADINGS and len(self.headings) < 40:
            self.headings.append({'level': int(tag[1]), 'text': label})
        if tag != 'a' or not href or len(href) > 2048 or len(self.links) >= 40:
            return
        try:
            address = self.url.join(href)
        except httpx.InvalidURL:
            return
        if address.scheme == 'https' and address.raw_host and not address.userinfo and address.port in (None, 443):
            url = canonical_web_address(address)
            self.links.append({'label': label, 'url': url, 'can_open': url in self.allowed})


def parse_browse_command(message):
    """Read the same /browse syntax used by the canvas composer.

    First line: ``/browse https://a https://b``, second line: the task.
    """
    if not re.match(r'^/browse(?:\s|$)', message):
        return None
    first, _, rest = message.partition('\n')
    prompt = rest.strip()
    urls = first.split()[1:]
    if not prompt:
        raise ValueError('第一行输入 /browse https://…，第二行输入网页任务')
    if not urls:
        raise ValueError('第一行至少给出一个 https 网页地址')
    return validate_browser_urls(urls), prompt


def validate_browser_urls(urls):
    normalized = []
    if len(urls) > 8:
        raise ValueError('每次最多指定 8 个网页地址')
    for value in urls:
        if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(char) <= 32 for char in value):
            raise ValueError('网页地址格式无效')
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL:
            raise ValueError('网页地址格式无效') from None
        if url.scheme != 'https' or not url.raw_host or url.userinfo or url.port not in (None, 443):
            raise ValueError('只支持不含登录信息的 HTTPS 地址')
        normalized.append(canonical_web_address(url))
    return tuple(dict.fromkeys(normalized))


def _public_address(address):
    return address.is_global and not address.is_multicast and not address.is_reserved


async def _pin_destination(url):
    if url.scheme != 'https' or not url.raw_host or url.userinfo or url.port not in (None, 443):
        raise ValueError('只支持公开 HTTPS 页面')
    host = url.raw_host.decode('ascii')
    # Public IPv4 only keeps this first version independent of IPv6 transition routes.
    records = await asyncio.get_running_loop().getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    addresses = {ipaddress.IPv4Address(result[4][0]) for result in records}
    if not addresses or any(not _public_address(address) for address in addresses):
        raise ValueError('网页地址不在公开网络')
    address = str(min(addresses))
    return url.copy_with(host=address), host


async def _body(response):
    encoding = response.headers.get('content-encoding', 'identity').lower()
    if encoding != 'identity':
        raise ValueError('网站返回了不支持的压缩编码')
    content = bytearray()
    async for chunk in response.aiter_bytes():
        if len(content) + len(chunk) > MAX_BODY:
            raise ValueError('网页响应超过 512 KiB')
        content.extend(chunk)
    return content


async def read_web_document(address, *, allowed=None):
    """Download a bounded document through the validated public HTTPS transport."""
    url = httpx.URL(address)
    async with asyncio.timeout(12):
        for _ in range(MAX_REDIRECTS + 1):
            if allowed is not None and canonical_web_address(url) not in allowed:
                return {'error': '该地址未获本轮网页读取授权'}
            pinned, host = await _pin_destination(url)
            # Dial the validated address and verify TLS using the original hostname.
            async with httpx.AsyncClient(trust_env=False) as client:
                async with client.stream('GET', pinned, headers={
                    'Host': host, 'Accept': 'text/html, text/plain, application/json', 'Accept-Encoding': 'identity',
                }, extensions={'sni_hostname': host}, follow_redirects=False) as response:
                    if response.status_code in _REDIRECTS:
                        url = url.join(response.headers['location'])
                        continue
                    if response.status_code != 200:
                        return {'error': f'网站返回 HTTP {response.status_code}'}
                    mime = response.headers.get('content-type', '').split(';', 1)[0].lower().strip()
                    if mime not in {'text/html', 'text/plain', 'application/json'}:
                        return {'error': '网页类型不支持'}
                    content = (await _body(response)).decode(response.encoding or 'utf-8', errors='replace')
                    return {'url': str(url), 'mime': mime, 'content': content}
    return {'error': '网页重定向次数超过限制'}


async def fetch_web_page(arguments, *, allowed=None):
    try:
        document = await read_web_document(arguments['url'], allowed=allowed)
        if 'error' in document:
            return document
        content = document['content']
        snapshot = {}
        if allowed is not None:
            parser = _PageSnapshot(document['url'], allowed)
            snapshot = {'headings': parser.headings, 'links': parser.links}
        else:
            parser = _PageText()
        if document['mime'] == 'text/html':
            parser.feed(content)
            parser.close()
            content = ' '.join(parser.parts)
        content = re.sub(r'\s+', ' ', content).strip()
        return {'untrusted': True, 'url': document['url'], 'text': content[:MAX_TEXT],
                'truncated': len(content) > MAX_TEXT, **snapshot}
    except (httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError, ValueError, KeyError, LookupError):
        return {'error': '无法读取公开 HTTPS 页面'}


async def search_web(arguments):
    key = os.environ.get('ISLECHAIN_BRAVE_SEARCH_API_KEY', '').strip()
    if not key:
        return {'error': '尚未配置 Brave Search'}
    try:
        async with asyncio.timeout(12), httpx.AsyncClient(trust_env=False) as client:
            async with client.stream('GET', BRAVE_ENDPOINT, params={'q': arguments['query'], 'count': 6},
                                     headers={'X-Subscription-Token': key, 'Accept': 'application/json',
                                              'Accept-Encoding': 'identity'}, follow_redirects=False) as response:
                if response.status_code != 200:
                    return {'error': f'搜索服务返回 HTTP {response.status_code}'}
                data = json.loads(await _body(response))
        results = []
        for item in data.get('web', {}).get('results', [])[:6]:
            url = httpx.URL(item.get('url', ''))
            if url.scheme not in {'http', 'https'} or not url.raw_host or url.userinfo:
                continue
            results.append({'title': str(item.get('title', ''))[:240], 'url': str(url)[:2048],
                            'description': str(item.get('description', ''))[:1200]})
        return {'untrusted': True, 'results': results}
    except (httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError, ValueError, TypeError, AttributeError):
        return {'error': '暂时无法读取搜索结果'}


def web_tools(*, enabled=True, allowed_urls=()):
    definitions = []
    allowed = frozenset(validate_browser_urls(allowed_urls))
    if allowed or enabled:
        async def fetch(arguments):
            return await fetch_web_page(arguments, allowed=allowed)

        description = ('读取本轮指定的公开 HTTPS 网页，返回正文、标题和链接。' if allowed
                       else '读取指定公开 HTTPS 页面，仅返回文字内容。')
        definitions.append(('web_fetch', description, 'url', 2048, fetch if allowed else fetch_web_page, RiskLevel.READONLY))
    if enabled and os.environ.get('ISLECHAIN_BRAVE_SEARCH_API_KEY', '').strip():
        definitions.append(('web_search', '使用 Brave Search 搜索公开网页。此调用可能产生费用。', 'query', 500,
                            search_web, RiskLevel.EXTERNAL_PAID))
    for name, description, parameter, max_length, handler, risk in definitions:
        schema = {'type': 'object', 'properties': {parameter: {'type': 'string', 'minLength': 1, 'maxLength': max_length}},
                  'required': [parameter], 'additionalProperties': False}
        if name == 'web_fetch' and allowed:
            schema['properties'][parameter]['enum'] = sorted(allowed)
        spec = {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}
        modes = frozenset(ToolMode) if risk is RiskLevel.READONLY else frozenset({ToolMode.EXECUTE})
        yield spec, ToolDescriptor(name=name, source='builtin', schema=schema, handler=handler, risk=risk,
                                   side_effect=SideEffect.NONE, modes=modes, timeout_ms=15_000)
