"""Expose selected installed text node versions through ToolGateway."""

from hashlib import sha256

from core import node_catalog
from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor, ToolMode


_TEXT_KINDS = {'host.text', 'host.pipeline'}


def _field_schema(field):
    component = field['component']
    schema = {'description': field['label']}
    if component == 'boolean':
        schema['type'] = 'boolean'
    elif component in ('number', 'slider'):
        schema['type'] = 'number'
        for bound in ('minimum', 'maximum'):
            if field.get(bound) is not None:
                schema[bound] = field[bound]
    else:
        schema.update(type='string', maxLength=16000)
        if component == 'dropdown':
            schema['enum'] = field['options']
    return schema


def plugin_tools(selected):
    """Yield model schemas and read-only descriptors for enabled immutable versions."""
    if not selected:
        return
    catalog = node_catalog.public_catalog()
    for item in catalog['definitions']:
        version = f"{item['typeId']}@{item['version']}"
        revision = catalog['hashes'].get(version)
        if not revision or version not in selected or item['execution']['kind'] not in _TEXT_KINDS:
            continue
        name = 'plugin_' + sha256(version.encode()).hexdigest()[:24]
        schema = {'type': 'object', 'additionalProperties': False, 'properties': {
            'params': {'type': 'object', 'additionalProperties': False, 'properties': {
                field['id']: _field_schema(field) for field in item['fields']},
            },
            'inputs': {'type': 'array', 'maxItems': 24, 'items': {'type': 'string', 'maxLength': 16000}},
        }}

        def execute(arguments, item=item, version=version, revision=revision):
            if node_catalog.public_catalog()['hashes'].get(version) != revision:
                return {'error': '节点版本已停用或变更'}
            try:
                result = node_catalog.execute(item, arguments.get('params', {}), arguments.get('inputs', []))
            except ValueError as exc:
                return {'error': str(exc)}
            return {'untrusted': True, 'node': version, **result}

        description = f"运行已安装的文本节点 {item['title']}（{version}）。{item.get('description') or ''}"
        spec = {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}
        yield spec, ToolDescriptor(name=name, source='plugin', schema=schema, handler=execute,
                                   risk=RiskLevel.READONLY, side_effect=SideEffect.NONE,
                                   modes=frozenset(ToolMode), timeout_ms=2000, revision=revision)
