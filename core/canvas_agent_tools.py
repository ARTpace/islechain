"""Canvas inspection tools registered through the shared agent gateway."""

import asyncio
import json

from core import node_catalog
from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor, ToolMode


def canvas_tool(name, description, schema, handler, *, modes=frozenset(ToolMode)):
    spec = {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}
    descriptor = ToolDescriptor(name=name, source='builtin', schema=schema, handler=handler,
                                risk=RiskLevel.READONLY, side_effect=SideEffect.NONE, modes=modes)
    return spec, descriptor


def canvas_inspection_tools(snapshot):
    if snapshot is None:
        return
    entries = (
        ('canvas_list_components', '查询配置型节点组件和执行器，以及完整节点定义 schema。创建 extension 前必须查询；nodeDefinition 是符合 schema 的 JSON 字符串。',
         lambda arguments: node_catalog.sdk()),
        ('canvas_read', '读取当前画布节点和连线。', lambda arguments: snapshot),
    )
    for name, description, handler in entries:
        schema = {'type': 'object', 'properties': {}, 'additionalProperties': False}
        yield canvas_tool(name, description, schema, handler)


def canvas_service_query(spec, call):
    """Adapt a verified read-only service handler using its original schema."""
    function = spec['function']

    async def invoke(arguments):
        try:
            return await call(function['name'], arguments)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            return {'error': str(exc)[:400]}

    _, descriptor = canvas_tool(function['name'], function['description'], function['parameters'], invoke,
                                modes=frozenset({ToolMode.EXECUTE}))
    return descriptor


def canvas_config_test_tool():
    async def run(arguments):
        try:
            definition = node_catalog.definition(json.loads(arguments['nodeDefinition']))
            if definition['execution']['kind'] not in ('host.text', 'host.pipeline'):
                return {'error': '配置测试仅接收声明式文本节点'}
            return await asyncio.to_thread(node_catalog.execute, definition,
                                           arguments.get('params', {}), arguments.get('inputs', []))
        except (KeyError, ValueError, TypeError) as exc:
            return {'error': str(exc)[:400]}

    schema = {'type': 'object', 'properties': {'nodeDefinition': {'type': 'string'}, 'params': {'type': 'object'},
              'inputs': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 24}},
              'required': ['nodeDefinition'], 'additionalProperties': False}
    return canvas_tool('canvas_test_config_node', '验证并测试声明式文本节点，返回真实文本输出。',
                       schema, run, modes=frozenset({ToolMode.EXECUTE}))
