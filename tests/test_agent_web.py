import asyncio
import json
import socket

import httpx

from core import agent_web
from core.agent_contracts import PolicyContext, RiskLevel, ToolMode, ToolResultStatus
from core.agent_tools import ToolGateway


def test_web_fetch_uses_validated_ip_and_original_tls_name(monkeypatch):
    requests = []

    def handler(request):
        requests.append((request.url.host, request.headers['host'], request.extensions['sni_hostname']))
        if request.url.path == '/old':
            return httpx.Response(302, headers={'location': 'https://docs.example/new', 'set-cookie': 'h=private'})
        assert 'cookie' not in request.headers
        return httpx.Response(200, headers={'content-type': 'text/html'},
                              text='<head>Hidden</head><main>Hello <b>World</b><script>Hidden</script></main>')

    async def resolve(_loop, host, *args, **kwargs):
        address = {'site.example': '1.1.1.1', 'docs.example': '8.8.8.8'}[host]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))]

    monkeypatch.setattr(asyncio.BaseEventLoop, 'getaddrinfo', resolve)
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handler), **options))
    result = asyncio.run(agent_web.fetch_web_page({'url': 'https://site.example/old'}))

    assert result == {'url': 'https://docs.example/new', 'text': 'Hello World', 'truncated': False, 'untrusted': True}
    assert requests == [('1.1.1.1', 'site.example', 'site.example'), ('8.8.8.8', 'docs.example', 'docs.example')]


def test_web_fetch_rejects_non_public_destination_before_http(monkeypatch):
    async def resolve(_loop, host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]

    def client(**options):
        raise AssertionError('Blocked address must not be connected')

    monkeypatch.setattr(asyncio.BaseEventLoop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx, 'AsyncClient', client)
    assert 'error' in asyncio.run(agent_web.fetch_web_page({'url': 'https://private.example/'}))


def test_paid_search_gateway_requires_approval(monkeypatch):
    monkeypatch.setenv('ISLECHAIN_BRAVE_SEARCH_API_KEY', 'fake-test-value')
    gateway = ToolGateway()
    for _, descriptor in agent_web.web_tools():
        gateway.register(descriptor)
    search = gateway.get('web_search')
    assert search.risk is RiskLevel.EXTERNAL_PAID
    assert search.modes == frozenset({ToolMode.EXECUTE})

    def client(**options):
        raise AssertionError('Unapproved paid search must not execute')

    monkeypatch.setattr(httpx, 'AsyncClient', client)
    denied = asyncio.run(gateway.execute('web_search', {'query': 'art classes'}, PolicyContext('alice', 'canvas')))
    assert denied.status is ToolResultStatus.DENIED
    assert denied.error_code == 'approval_denied'


def test_search_reads_only_documents_and_keeps_query_in_parameter(monkeypatch):
    monkeypatch.setenv('ISLECHAIN_BRAVE_SEARCH_API_KEY', 'fake-test-value')

    def handler(request):
        assert str(request.url.copy_with(query=None)) == agent_web.BRAVE_ENDPOINT
        assert request.url.params['q'] == 'art & classes'
        assert request.headers['x-subscription-token'] == 'fake-test-value'
        return httpx.Response(200, json={'web': {'results': [
            {'title': 'Art Class', 'description': 'An introduction', 'url': 'https://docs.example/'},
            {'title': 'Unsupported', 'url': 'javascript:void(0)'},
        ]}})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handler), **options))
    result = asyncio.run(agent_web.search_web({'query': 'art & classes'}))
    assert result == {'untrusted': True, 'results': [
        {'title': 'Art Class', 'description': 'An introduction', 'url': 'https://docs.example/'},
    ]}


def test_canvas_runtime_executes_opted_in_fetch_through_gateway(monkeypatch):
    from core.canvas_agent import run_model

    monkeypatch.delenv('ISLECHAIN_BRAVE_SEARCH_API_KEY', raising=False)
    requests = []

    async def fetch(arguments):
        assert arguments == {'url': 'https://docs.example/'}
        return {'untrusted': True, 'text': 'Art class starts at nine.'}

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert 'web_fetch' in {tool['function']['name'] for tool in payload['tools']}
        if len(requests) == 1:
            message = {'role': 'assistant', 'tool_calls': [{'id': 'read-doc', 'type': 'function', 'function': {
                'name': 'web_fetch', 'arguments': '{"url":"https://docs.example/"}',
            }}]}
        else:
            assert json.loads(payload['messages'][-1]['content'])['text'] == 'Art class starts at nine.'
            message = {'role': 'assistant', 'content': 'Class starts at 9.'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(agent_web, 'fetch_web_page', fetch)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(handler), **options))
    result = asyncio.run(run_model('https://model.example/', {}, 'test', [], [], enable_web=True,
                                   policy_context=PolicyContext('alice', 'canvas', mode=ToolMode.ASK)))
    assert result['text'] == 'Class starts at 9.'
    assert len(requests) == 2
