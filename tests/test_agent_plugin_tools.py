import asyncio
import json

import httpx
import pytest

from core import node_catalog
from core.agent_contracts import PolicyContext, ToolMode, ToolResultStatus
from core.agent_plugin_tools import plugin_tools
from core.agent_tools import ToolGateway


def _node(type_id, execution):
    return {'typeId': type_id, 'version': '1.0.0', 'title': 'Format text', 'execution': execution,
            'fields': [{'id': 'text', 'label': 'Text', 'component': 'textarea', 'default': 'default'},
                       {'id': 'prefix', 'label': 'Prefix', 'component': 'dropdown',
                        'options': ['A: ', 'B: '], 'default': 'A: '}]}


def test_selected_declarative_nodes_use_existing_executor_and_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(node_catalog, 'catalog_path', lambda: tmp_path / 'catalog.json')
    formatter = node_catalog.install(_node('format.text', {'kind': 'host.text', 'textField': 'text',
                                                           'prefixField': 'prefix', 'operation': 'uppercase'}))
    pipeline = node_catalog.install(_node('format.pipeline', {'kind': 'host.pipeline', 'textField': 'text',
                                                              'steps': [{'operation': 'trim'}, {'operation': 'lowercase'}]}))
    assert list(plugin_tools([])) == []
    tools = list(plugin_tools(['format.text@1.0.0', 'format.pipeline@1.0.0']))
    assert len(tools) == 2
    context = PolicyContext('alice', 'canvas', mode=ToolMode.PLAN)
    gateway = ToolGateway()
    for spec, descriptor in tools:
        gateway.register(descriptor)
        assert spec['function']['name'] == descriptor.name
        assert spec['function']['parameters'] == descriptor.schema
    by_revision = {descriptor.revision: descriptor for _, descriptor in tools}
    formatter_tool = by_revision[node_catalog.digest(formatter)].name
    pipeline_tool = by_revision[node_catalog.digest(pipeline)].name

    def call(name, params):
        return asyncio.run(gateway.execute(name, {'params': params}, context))

    formatted = call(formatter_tool, {'text': 'a book', 'prefix': 'B: '})
    assert formatted.status is ToolResultStatus.COMPLETED
    assert formatted.data['outputs']['text'] == 'B: A BOOK'
    assert formatted.data['untrusted'] is True
    assert call(formatter_tool, {'prefix': 'unknown'}).error_code == 'invalid_arguments'
    assert call(pipeline_tool, {'text': 'HELLO  '}).data['outputs']['text'] == 'hello'

    node_catalog.set_enabled('format.text', '1.0.0', False, node_catalog.public_catalog()['revision'])
    assert '停用' in call(formatter_tool, {}).data['error']
    assert list(plugin_tools(['format.text@1.0.0'])) == []


def test_unsupported_executors_are_excluded_even_when_selected(monkeypatch):
    definitions = [_node(f'plugin.node{index}', {'kind': kind}) for index, kind in enumerate(
        ('worker.python', 'host.http', 'host.cli', 'comfy.workflow'))]
    keys = {f"{item['typeId']}@{item['version']}": node_catalog.digest(item) for item in definitions}
    monkeypatch.setattr(node_catalog, 'public_catalog', lambda: {'definitions': definitions, 'hashes': keys})
    assert list(plugin_tools(list(keys))) == []


def test_canvas_runtime_dispatches_selected_plugin_and_honors_tool_scope(tmp_path, monkeypatch):
    from core.canvas_agent import run_model

    monkeypatch.setattr(node_catalog, 'catalog_path', lambda: tmp_path / 'catalog.json')
    node_catalog.install(_node('format.text', {'kind': 'host.text', 'textField': 'text', 'operation': 'uppercase'}))
    key = 'format.text@1.0.0'
    _, descriptor = next(plugin_tools([key]))
    requests = []

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            assert descriptor.name in {spec['function']['name'] for spec in payload.get('tools', [])}
            message = {'role': 'assistant', 'tool_calls': [{'id': 'format', 'type': 'function', 'function': {
                'name': descriptor.name, 'arguments': '{"params":{"text":"Example"}}',
            }}]}
        else:
            assert json.loads(payload['messages'][-1]['content'])['outputs']['text'] == 'EXAMPLE'
            message = {'role': 'assistant', 'content': 'EXAMPLE'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs))
    scope = PolicyContext('alice', 'canvas', allowed_tools=frozenset({descriptor.name}), mode=ToolMode.PLAN)
    result = asyncio.run(run_model('https://model.example', {}, 'test-model', [], [], policy_context=scope,
                                   plugin_versions=[key]))
    assert len(requests) == 2
    assert result['text'] == 'EXAMPLE'


def test_canvas_plugin_selection_requires_exact_version_keys():
    from pydantic import ValidationError

    from routers.mcp_tools import AgentRequest

    base = {'canvasId': 'canvas', 'prompt': 'Format the text', 'snapshot': {}}
    assert AgentRequest(**base, pluginTools=['format.text@1.0.0']).pluginTools == ['format.text@1.0.0']
    for invalid in ('format.text', 'format.text@latest', 'format.text@1.0', '../format@1.0.0'):
        with pytest.raises(ValidationError):
            AgentRequest(**base, pluginTools=[invalid])
