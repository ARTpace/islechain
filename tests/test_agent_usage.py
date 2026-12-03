import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from core.agent_usage import UsageBudget, UsageContext, usage_summary


def test_usage_totals_follow_account_session_and_tool(tmp_path):
    context = UsageContext(tmp_path, 'owner', 'party', 'session', 'artist', 'openrouter')
    context.record('model', {'prompt_tokens': 12, 'completion_tokens': 3, 'cost': 0.04, 'untrusted': 'private'})
    context.record('image', {'cost': '0.15', 'currency': 'cny'}, tool='image_generate')
    context.record('image', {'cost': 'NaN'}, tool='image_generate')
    UsageContext(tmp_path, 'someone-else', 'party', 'session').record('model', {'total_tokens': 10})

    summary = usage_summary(tmp_path, 'owner', session='session', persona='artist', limit=1)
    assert summary['totals'] == {
        'requests': 3, 'requests_with_tokens': 1, 'requests_with_cost': 2,
        'input_tokens': 12, 'output_tokens': 3, 'total_tokens': 15,
        'cost_by_currency': {'USD': '0.040000000', 'CNY': '0.150000000'},
    }
    assert summary['records'][0]['cost'] is None
    assert usage_summary(tmp_path, 'owner', tool='image_generate')['totals']['requests'] == 2
    assert usage_summary(tmp_path, 'someone-else')['totals']['total_tokens'] == 10
    assert 'private' not in str(usage_summary(tmp_path, 'owner'))


def test_usage_writes_are_atomic_under_simultaneous_calls(tmp_path):
    context = UsageContext(tmp_path, 'owner', 'chat')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda count: context.record('model', {'total_tokens': count}), range(20)))

    summary = usage_summary(tmp_path, 'owner')
    assert summary['totals']['total_tokens'] == sum(range(20))
    assert len({record['id'] for record in summary['records']}) == 20


def test_model_tool_rounds_record_each_response(tmp_path, monkeypatch):
    import httpx

    from core.canvas_agent import run_model

    calls = iter([
        {'role': 'assistant', 'tool_calls': [{'id': '1', 'type': 'function',
                                             'function': {'name': 'canvas_read', 'arguments': '{}'}}]},
        {'role': 'assistant', 'content': '已读取'},
    ])

    def handler(_request):
        return httpx.Response(200, json={'choices': [{'message': next(calls)}], 'usage': {'total_tokens': 10}})

    client = httpx.AsyncClient
    monkeypatch.setattr('core.agent_runtime.httpx.AsyncClient',
                        lambda **options: client(transport=httpx.MockTransport(handler), **options))
    context = UsageContext(tmp_path, 'owner', 'canvas', 'run')
    result = asyncio.run(run_model('https://model.test/v1', {}, 'test', [], [],
                                   snapshot={'nodes': [], 'connections': []}, usage_context=context))
    assert result['text'] == '已读取'
    assert usage_summary(tmp_path, 'owner', session='run')['totals']['total_tokens'] == 20


def test_usage_idempotency_keeps_each_submission_once(tmp_path):
    context = UsageContext(tmp_path, 'owner', 'rodin3d')
    context.record('model', {'cost': '0.01', 'currency': 'USD'}, request_id='submission', tool='model3d_generate')
    context.record('model', {'cost': '0.01', 'currency': 'USD'}, request_id='submission', tool='model3d_generate')
    assert usage_summary(tmp_path, 'owner')['totals']['requests'] == 1


def test_usage_final_observation_fills_missing_fields_without_replacing_cost(tmp_path):
    context = UsageContext(str(tmp_path), 'owner', 'rodin3d', 'job', provider='hunyuan')
    fields = {'tool': 'model3d_generate', 'request_id': 'model3d:job'}
    context.record('model', {'cost': '0.2', 'currency': 'USD'}, **fields)
    original = usage_summary(tmp_path, 'owner')['records'][0]
    asyncio.run(context.fill_missing_async('model', {'total_tokens': 12, 'cost': '9', 'currency': 'CNY'}, **fields))
    asyncio.run(context.fill_missing_async('different', {'input_tokens': 100}, **fields))
    result = usage_summary(tmp_path, 'owner')
    assert result['totals']['requests'] == 1
    assert result['records'][0] == {**original, 'total_tokens': 12}


@pytest.mark.parametrize(('budget', 'usage', 'provider', 'reason'), [
    (UsageBudget(10), {'total_tokens': 10}, 'test', '达到 10 Token 限额'),
    (UsageBudget(10), {}, 'test', '无法核实剩余预算'),
    (UsageBudget(cost_limit=Decimal('0.10'), currency='USD'), {'cost': '0.10', 'currency': 'usd'}, 'test', '达到 0.10 USD 限额'),
    (UsageBudget(cost_limit=Decimal('0.10'), currency='USD'), {'cost': '0.10'}, 'openrouter', '达到 0.10 USD 限额'),
    (UsageBudget(cost_limit=Decimal('0.10'), currency='USD'), {'cost': '0.05', 'currency': 'CNY'}, 'openrouter', '未返回可核对的 USD 费用'),
    (UsageBudget(cost_limit=Decimal('0.10'), currency='USD'), {'cost': '0.05'}, 'test', '未返回可核对的 USD 费用'),
])
def test_usage_budget_stops_tool_dispatch_and_followup(tmp_path, monkeypatch, budget, usage, provider, reason):
    import httpx

    from core.canvas_agent import run_model
    from core.mcp_tools import MCPError

    requests = []
    events = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'tool_calls': [
            {'id': '1', 'type': 'function', 'function': {'name': 'canvas_read', 'arguments': '{}'}}]}}], 'usage': usage})

    async def emit(item):
        events.append(item)

    client = httpx.AsyncClient
    monkeypatch.setattr('core.agent_runtime.httpx.AsyncClient',
                        lambda **options: client(transport=httpx.MockTransport(handler), **options))
    context = UsageContext(tmp_path, 'owner', 'canvas', 'run', provider=provider, budget=budget)
    with pytest.raises(MCPError, match=reason):
        asyncio.run(run_model('https://model.test/v1', {}, 'test', [], [], emit=emit,
                              snapshot={'nodes': [], 'connections': []}, usage_context=context))
    assert len(requests) == 1
    assert not any(item['type'] == 'tool' for item in events)
    assert any(reason in item['message'] for item in events if 'message' in item)


def test_cost_limit_accumulates_decimal_without_requiring_tokens():
    budget = UsageBudget(cost_limit=Decimal('0.30'), currency='USD')
    budget.observe({'cost': '0.10', 'currency': 'USD'})
    assert budget.stop_reason() == ''
    budget.observe({'cost': '0.20', 'currency': 'USD'})
    assert budget.cost_consumed == Decimal('0.30')
    assert '达到 0.30 USD 限额' in budget.stop_reason()


def test_cache_telemetry_records_only_reported_hits(tmp_path):
    context = UsageContext(tmp_path, 'owner', 'canvas', 'run')
    context.record('model', {'prompt_tokens_details': {'cached_tokens': 720}})
    context.record('model', {'cache_read_input_tokens': 55})
    context.record('model', {})
    data = usage_summary(tmp_path, 'owner')
    assert data['totals']['cached_input_tokens'] == 775
    assert [item.get('cached_input_tokens') for item in data['records']] == [None, 55, 720]


def test_usage_http_endpoint_is_owner_isolated(tmp_path, monkeypatch):
    from importlib import import_module

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import main

    route = import_module('routers.agent_runs')
    app = FastAPI()
    app.include_router(route.router)
    monkeypatch.setattr(main, 'USER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'get_username_by_token', lambda token: 'alice' if token == 'alice' else None)
    UsageContext(tmp_path, main.account_dirname('alice'), 'chat', 'session').record('model', {'total_tokens': 3})
    UsageContext(tmp_path, main.account_dirname('bob'), 'chat', 'session').record('model', {'total_tokens': 9})

    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 12345)) as client:
        assert client.get('/api/agent/runs/usage').status_code == 401
        response = client.get('/api/agent/runs/usage', params={'token': 'alice', 'owner': 'bob', 'session': 'session'})
    assert response.status_code == 200
    assert response.json()['totals']['total_tokens'] == 3
