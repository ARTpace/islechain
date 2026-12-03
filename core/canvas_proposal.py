"""Validate proposed edits with the canvas node and connection contracts."""

import json
import math

from core import node_catalog
from core.mcp_tools import MCPError
from core.node_ports import canvas_ports, validate_bindings


NODE_TYPES = {
    'cliGen': 'CLI 能力调用节点（旧版通用节点，兼容已存画布）：调用 /api/cli/run',
    'cliComfy': 'Comfy CLI 专属节点：本地生图 / 工作流 / 模型查询',
    'cliTripo': 'Tripo CLI 专属节点：3D 生成与账号能力',
    'cliJimeng': '即梦 CLI 专属节点',
    'cliCodex': 'Codex CLI 专属节点',
    'cliGemini': 'Antigravity / Gemini CLI 专属节点',
    'comfy': '已测试的 ComfyUI 工作流节点（必须由构建工具提供产物引用）',
    'extension': '通用扩展节点，支持文本及可信图片 worker（定义需符合 canvas_list_components 返回的 schema）',
    'prompt': '文本提示词', 'llm': 'AI 文本', 'image': '图片', 'generator': '图片生成',
    'output': '输出', 'gameIdea': '游戏灵感', 'gamePlan': '游戏策划',
    'gameAssets': '需求与资产拆解', 'gameDevelop': '游戏开发', 'gameTest': '试玩与场景',
    'gameRelease': '游戏交付', 'gameModelAsset': '模型资产', 'gameModel3d': '3D 模型生成',
    'gameAnimate3d': '3D 动画', 'gameSpeech': '音频生成', 'gameFile': '文件资料', 'gameScene': '试玩与场景',
}
EDIT_FIELDS = {'text', 'instruction', 'idea', 'feedback', 'chatInput', 'systemPrompt', 'name', 'audioOperation', 'audioPrompt', 'modelPrompt', 'nodeDefinition', 'comfyBuildId', 'comfyRevision'}
PROPOSAL_SCHEMA = {'type': 'object', 'properties': {
    'summary': {'type': 'string'},
    'nodes': {'type': 'array', 'maxItems': 24, 'items': {'type': 'object', 'properties': {
        'id': {'type': 'string'}, 'type': {'type': 'string', 'enum': list(NODE_TYPES)},
        'x': {'type': 'number'}, 'y': {'type': 'number'},
        'fields': {'type': 'object', 'properties': {key: {'type': 'string'} for key in sorted(EDIT_FIELDS)}, 'additionalProperties': False}},
        'required': ['id', 'type'], 'additionalProperties': False}},
    'updates': {'type': 'array', 'maxItems': 24, 'items': {'type': 'object', 'properties': {
        'id': {'type': 'string'}, 'fields': {'type': 'object', 'properties': {key: {'type': 'string'} for key in sorted(EDIT_FIELDS)}, 'additionalProperties': False}}, 'required': ['id', 'fields'], 'additionalProperties': False}},
    'connections': {'type': 'array', 'maxItems': 64, 'items': {'type': 'object', 'properties': {
        'from': {'type': 'string'}, 'to': {'type': 'string'},
        'bindings': {'type': 'array', 'minItems': 1, 'maxItems': 24, 'items': {
            'type': 'object', 'properties': {'source': {'type': 'string'}, 'target': {'type': 'string'},
                'index': {'type': 'integer', 'minimum': 0, 'maximum': 7}},
            'required': ['source', 'target'], 'additionalProperties': False}}},
        'required': ['from', 'to'], 'additionalProperties': False}},
}, 'required': ['summary', 'nodes', 'connections'], 'additionalProperties': False}

def _image_worker_node(item):
    if item.get('type') != 'extension':
        return False
    try:
        raw = item.get('fields', {}).get('nodeDefinition', item.get('nodeDefinition', 'null'))
        definition = json.loads(raw)
    except (ValueError, TypeError):
        return False
    execution = definition.get('execution') if isinstance(definition, dict) else None
    return isinstance(execution, dict) and execution.get('kind') == 'worker.python' and execution.get('media') is True


def validate_proposal(value, snapshot):
    if not isinstance(value, dict) or set(value) - {'summary', 'nodes', 'updates', 'connections'}:
        raise MCPError('工作流方案格式无效')
    current = {item['id']: item for item in snapshot.get('nodes', [])}
    added, updates, links = value.get('nodes', []), value.get('updates', []), value.get('connections', [])
    if not all(isinstance(items, list) for items in (added, updates, links)) or len(added) > 24 or len(updates) > 24 or len(links) > 64:
        raise MCPError('工作流超过单次节点或连线限制')
    ids = set(current)
    for index, node in enumerate(added):
        if not isinstance(node, dict) or set(node) - {'id', 'type', 'x', 'y', 'fields'}:
            raise MCPError('节点格式无效')
        node_id = node.get('id')
        if not isinstance(node_id, str) or not node_id or len(node_id) > 100 or node_id in ids or node.get('type') not in NODE_TYPES:
            raise MCPError('节点 ID 重复或类型不支持')
        if node['type'].startswith('game') and not snapshot.get('projectId'):
            raise MCPError('请先在游戏画布中初始化工程，再创建游戏节点')
        ids.add(node_id)
        for axis, default in (('x', index * 440), ('y', 0)):
            position = node.setdefault(axis, default)
            if not isinstance(position, (int, float)) or not math.isfinite(position) or abs(position) > 100000:
                raise MCPError('节点坐标无效')
    for node in [*added, *updates]:
        if not isinstance(node, dict) or not isinstance(node.get('fields', {}), dict):
            raise MCPError('节点属性无效')
        if set(node.get('fields', {})) - EDIT_FIELDS or any(not isinstance(v, str) or len(v) > 16000 for v in node.get('fields', {}).values()):
            raise MCPError('节点包含不允许修改的属性')
        node_fields = node.get('fields', {})
        if {'comfyBuildId', 'comfyRevision'} & set(node_fields) or node.get('type') == 'comfy':
            if node not in added or node.get('type') != 'comfy' or not all(
                isinstance(node_fields.get(key), str) and len(node_fields[key]) == size
                and all(c in '0123456789abcdef' for c in node_fields[key])
                for key, size in (('comfyBuildId', 32), ('comfyRevision', 64))
            ):
                raise MCPError('ComfyUI 节点只能引用已测试的新构建产物')
        if 'nodeDefinition' in node_fields:
            if node not in added or node.get('type') != 'extension':
                raise MCPError('节点定义只允许用于新增配置型节点')
            node_fields['nodeDefinition'] = json.dumps(node_catalog.definition(json.loads(node_fields['nodeDefinition'])), ensure_ascii=False)
        if node in added and node.get('type') == 'extension' and not node_fields.get('nodeDefinition'):
            raise MCPError('配置型节点缺少定义')
        if 'audioOperation' in node.get('fields', {}) and node['fields']['audioOperation'] not in ('speech', 'sound-effect', 'music', 'audio-scene'):
            raise MCPError('音频模式无效')
    for update in updates:
        if set(update) - {'id', 'fields'} or update.get('id') not in current:
            raise MCPError('修改目标节点不存在')
    edges = [(item.get('from'), item.get('to')) for item in snapshot.get('connections', [])]
    proposed_edges, mapped_targets = set(), set()
    all_nodes = {**current, **{node['id']: node for node in added}}
    for link in links:
        if (not isinstance(link, dict) or set(link) - {'from', 'to', 'bindings'}
                or not isinstance(link.get('from'), str) or not isinstance(link.get('to'), str)
                or link['from'] not in ids or link['to'] not in ids or link['from'] == link['to']):
            raise MCPError('连线目标无效')
        edge = (link['from'], link['to'])
        rules = snapshot.get('connectionRules')
        source, target = all_nodes[edge[0]], all_nodes[edge[1]]
        raw = target.get('fields', {}).get('nodeDefinition', target.get('nodeDefinition', 'null'))
        try:
            target_definition = json.loads(raw) if target['type'] == 'extension' else None
            named = isinstance(target_definition, dict) and bool(target_definition.get('ports'))
            if named:
                validate_bindings(source, target, link.get('bindings'))
                mapped_targets.add(target['id'])
            elif 'bindings' in link:
                raise ValueError('端口映射只能连接到声明命名端口的节点')
        except (ValueError, TypeError) as error:
            raise MCPError(str(error)) from error

        image_connection = (target['type'] == 'extension' and source['type'] in
                            ('image', 'output', 'group', 'imageGen', 'generator', 'comfy', 'msgen', 'rh', 'minimax', 'video', 'ltxDirector')
                            and _image_worker_node(target) or source['type'] == 'extension' and target['type'] == 'output' and _image_worker_node(source))
        if rules is not None and [source['type'], target['type']] not in rules and not image_connection and not named:
            raise MCPError('这些节点类型不支持直接连接，请调整工作流')
        if edge in proposed_edges or edge in edges and 'bindings' not in link:
            raise MCPError('重复连线')
        proposed_edges.add(edge)
        if edge not in edges:
            edges.append(edge)
    # ponytail: validate the effective incoming edges, including unchanged bindings.
    effective = {(item['from'], item['to']): item for item in snapshot.get('connections', [])}
    effective.update({(item['from'], item['to']): item for item in links})
    for target_id in mapped_targets:
        singles = set()
        target = all_nodes[target_id]
        try:
            inputs = {port['id']: port for port in canvas_ports(target, 'inputs')}
            for link in effective.values():
                if link['to'] != target_id:
                    continue
                validate_bindings(all_nodes[link['from']], target, link.get('bindings'))
                for binding in link['bindings']:
                    if not inputs[binding['target']].get('multiple'):
                        if binding['target'] in singles:
                            raise ValueError('单值端口被多条连线重复绑定')
                        singles.add(binding['target'])
        except (ValueError, TypeError, KeyError) as error:
            raise MCPError(f'入站端口映射无效：{error}') from error
    # All existing nodes may be present; detect only cycles introduced by proposals.
    for start, end in [(link['from'], link['to']) for link in links]:
        pending, visited = [end], set()
        while pending:
            target = pending.pop()
            if target == start:
                raise MCPError('新连线会形成循环')
            if target not in visited:
                visited.add(target)
                pending.extend(b for a, b in edges if a == target)
    if not isinstance(value.get('summary'), str) or len(value['summary']) > 4000:
        raise MCPError('方案摘要无效')
    # A proposal has nested fields and optional coordinates; validate the materialized
    # canvas, never apply the persisted schema directly to the proposal envelope.
    from core.canvas_schema import enforce_enabled, validate_canvas, report_warnings
    def materialize(items):
        result = []
        for index, item in enumerate(items):
            node = {**item, **item.get('fields', {})}
            node.setdefault('x', index * 440)
            node.setdefault('y', 0)
            if node.get('type') == 'prompt':
                node.setdefault('text', '')
            result.append(node)
        return result
    baseline = {'id': '0' * 32, 'schema_version': 1,
                'nodes': materialize(list(current.values())), 'connections': snapshot.get('connections', [])}
    candidate_nodes = {node['id']: dict(node) for node in baseline['nodes']}
    candidate_nodes.update({node['id']: node for node in materialize(added)})
    for update in updates:
        candidate_nodes[update['id']].update(update.get('fields', {}))
    effective = {(edge['from'], edge['to']): edge for edge in baseline['connections']}
    effective.update({(edge['from'], edge['to']): edge for edge in links})
    candidate = {**baseline, 'nodes': list(candidate_nodes.values()), 'connections': list(effective.values())}
    existing_errors = {(error['code'], error['path']) for error in validate_canvas(baseline)}
    errors = [error for error in validate_canvas(candidate) if (error['code'], error['path']) not in existing_errors]
    if errors and enforce_enabled(candidate):
        raise MCPError('工作流方案不符合画布结构要求')
    if errors:
        from core.user_paths import user_data_dir
        report_warnings(errors, user_data_dir())
    return value
