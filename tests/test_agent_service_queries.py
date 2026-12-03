import asyncio
import json
from types import SimpleNamespace

import httpx

from core.agent_contracts import PolicyContext, ToolMode
from core.agent_runtime import run_model
from core.comfy_workflow_builds import ComfyBuilds


def test_queries_keep_modes_and_validate_arguments_through_gateway(tmp_path, monkeypatch):
    workflow = tmp_path / 'sample.json'
    workflow.write_text(json.dumps({'1': {'class_type': 'Example', 'inputs': {}}}), encoding='utf-8')
    service = ComfyBuilds(tmp_path / 'builds', tmp_path, 'alice', 'canvas', 'local')
    calls = []
    dcc = SimpleNamespace(tools=lambda: [{
        'type': 'function', 'function': {'name': 'dcc_list_jobs', 'description': 'List',
                                        'parameters': {'type': 'object', 'additionalProperties': False}},
    }])

    async def read_dcc(name, arguments):
        calls.append((name, arguments))
        return {'jobs': []}

    dcc.call = read_dcc
    responses = iter([
        {'role': 'assistant', 'tool_calls': [
            {'id': 'bad', 'type': 'function', 'function': {'name': 'dcc_list_jobs', 'arguments': '{"extra":true}'}},
            {'id': 'list', 'type': 'function', 'function': {'name': 'dcc_list_jobs', 'arguments': '{}'}},
            {'id': 'template', 'type': 'function', 'function': {'name': 'comfy_read_template', 'arguments': '{"name":"sample.json"}'}},
        ]},
        {'role': 'assistant', 'content': 'Done'},
        {'role': 'assistant', 'content': 'Read-only mode'},
    ])
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={'choices': [{'message': next(responses)}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    options = {'snapshot': {'nodes': [], 'connections': []}, 'comfy': service, 'dcc': dcc}
    asyncio.run(run_model('https://example.test', {}, 'test', [], [], **options,
                          policy_context=PolicyContext('alice', 'canvas')))
    asyncio.run(run_model('https://example.test', {}, 'test', [], [], **options,
                          policy_context=PolicyContext('alice', 'canvas', mode=ToolMode.VERIFY)))
    assert calls == [('dcc_list_jobs', {})]
    denied, jobs, template = (json.loads(message['content']) for message in requests[1]['messages'][-3:])
    assert denied['denied'] is True
    assert jobs == {'jobs': []}
    assert template['workflow']['1']['class_type'] == 'Example'
    for name in ('dcc_list_jobs', 'comfy_read_template', 'canvas_get_plugin_sdk', 'comfy_find_models'):
        assert name in {tool['function']['name'] for tool in requests[0]['tools']}
        assert name not in {tool['function']['name'] for tool in requests[2]['tools']}


def test_dcc_agent_observes_products_without_persisting_metadata(tmp_path, monkeypatch):
    from core import dcc_bridge

    monkeypatch.setattr(dcc_bridge, 'user_data_dir', lambda: str(tmp_path))
    assert dcc_bridge.list_jobs(inspect_products=True) == []
    assert not (tmp_path / 'dcc-jobs').exists()
    job_id = 'a' * 12
    directory = tmp_path / 'dcc-jobs' / job_id
    output = directory / 'out'
    output.mkdir(parents=True)
    (output / 'notes.txt').write_text('Test', encoding='utf-8')
    job_path = directory / 'job.json'
    item = {'id': job_id, 'owner': 'alice', 'canvasId': 'canvas', 'status': 'staged', 'dir': str(directory)}
    job_path.write_text(json.dumps(item), encoding='utf-8')
    jobs = dcc_bridge.list_jobs(canvas_id='canvas', owner='alice', inspect_products=True)
    assert jobs[0]['status'] == 'produced'
    assert jobs[0]['products'][0]['name'] == 'notes.txt'
    assert json.loads(job_path.read_text(encoding='utf-8')) == item
