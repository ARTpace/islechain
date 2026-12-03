import asyncio
import json
import socket

import httpx
import pytest

from core.agent_web import validate_browser_urls, web_tools
from core.agent_contracts import PolicyContext, ToolMode
from core.agent_tools import ToolGateway


def test_explicit_webpage_addresses_are_normalized_without_dns():
    assert validate_browser_urls(['https://docs.example#a', 'https://docs.example/#b',
                                  'https://docs.example/about?q=1']) == (
        'https://docs.example/', 'https://docs.example/about?q=1')
    for value in ('http://docs.example/', 'https://name@docs.example/', 'https://docs.example:8443/',
                  'about', 'https://docs.example/with space'):
        with pytest.raises(ValueError):
            validate_browser_urls([value])


def test_static_snapshot_reads_only_authorized_document(monkeypatch):
    _, descriptor = next(web_tools(allowed_urls=['https://docs.example', 'https://docs.example/about']))
    gateway = ToolGateway()
    gateway.register(descriptor)
    calls = []

    async def resolve(loop, host, *args, **kwargs):
        assert host == 'docs.example'
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('1.1.1.1', 443))]

    def handler(request):
        calls.append(request.url.path)
        assert request.url.host == '1.1.1.1'
        return httpx.Response(200, headers={'Content-Type': 'text/html'}, text=(
            '<h1>Art <em>classes</em></h1><a href="/about">About</a>'
            '<a href="/other">Other</a><script>ignore this</script>'
            '<img src="/photo.png"><iframe src="/frame"></iframe>'
        ))

    client = httpx.AsyncClient
    monkeypatch.setattr(asyncio.BaseEventLoop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handler), **options))
    context = PolicyContext('alice', 'canvas', mode=ToolMode.ASK)
    result = asyncio.run(gateway.execute('web_fetch', {'url': 'https://docs.example/'}, context))

    assert calls == ['/']
    assert result.data['untrusted'] is True
    assert result.data['text'] == 'Art classes About Other'
    assert result.data['headings'] == [{'level': 1, 'text': 'Art classes'}]
    assert result.data['links'] == [
        {'label': 'About', 'url': 'https://docs.example/about', 'can_open': True},
        {'label': 'Other', 'url': 'https://docs.example/other', 'can_open': False},
    ]
    result = asyncio.run(gateway.execute('web_fetch', {'url': 'https://docs.example/other'}, context))
    assert result.error_code == 'invalid_arguments'
    assert calls == ['/']


def test_snapshot_checks_redirect_before_resolving_next_destination(monkeypatch):
    _, descriptor = next(web_tools(allowed_urls=['https://docs.example/start?q=one']))
    resolved = []

    async def resolve(loop, host, *args, **kwargs):
        resolved.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('1.1.1.1', 443))]

    def handler(request):
        assert request.url.query == b'q=one'
        return httpx.Response(302, headers={'Location': 'https://other.example/destination'})

    client = httpx.AsyncClient
    monkeypatch.setattr(asyncio.BaseEventLoop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handler), **options))
    result = asyncio.run(descriptor.handler({'url': 'https://docs.example/start?q=one'}))
    assert result == {'error': '该地址未获本轮网页读取授权'}
    assert resolved == ['docs.example']


def test_canvas_runtime_returns_snapshot_to_the_next_model_round(monkeypatch):
    from core.agent_runtime import run_model

    model_calls = []
    events = []

    async def emit(event):
        events.append(event)

    def handle(request):
        if request.url.host == '1.1.1.1':
            return httpx.Response(200, headers={'Content-Type': 'text/html'}, text='<h1>Class schedule</h1>')
        payload = json.loads(request.content)
        model_calls.append(payload)
        if len(model_calls) == 1:
            assert all(spec['function']['name'] != 'browser_snapshot' for spec in payload['tools'])
            tool = next(spec for spec in payload['tools'] if spec['function']['name'] == 'web_fetch')
            assert tool['function']['parameters']['properties']['url']['enum'] == ['https://docs.example/']
            message = {'role': 'assistant', 'tool_calls': [{'id': 'read', 'type': 'function', 'function': {
                'name': 'web_fetch', 'arguments': '{"url":"https://docs.example/"}',
            }}]}
        else:
            result = json.loads(payload['messages'][-1]['content'])
            assert result['headings'] == [{'level': 1, 'text': 'Class schedule'}]
            message = {'role': 'assistant', 'content': 'Class schedule'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    async def resolve(loop, host, *args, **kwargs):
        assert host == 'docs.example'
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('1.1.1.1', 443))]

    client = httpx.AsyncClient
    monkeypatch.setattr(asyncio.BaseEventLoop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handle), **options))
    result = asyncio.run(run_model('https://model.example/', {}, 'test', [], [],
                                   policy_context=PolicyContext('alice', 'canvas', mode=ToolMode.ASK),
                                   browser_urls=['https://docs.example/'], enable_web=True, emit=emit))
    assert result['text'] == 'Class schedule'
    assert len(model_calls) == 2
    assert [item for item in events if item['type'] == 'browser_snapshot'] == [
        {'type': 'browser_snapshot', 'url': 'https://docs.example/', 'text': 'Class schedule', 'truncated': False},
    ]
