"""Compose the trusted prompt for a canvas task."""

from functools import lru_cache
import json
from pathlib import Path
import re


_PROMPTS = Path(__file__).with_name('agent_prompts')
_DOMAIN_HINTS = {
    'comfy': re.compile(r'comfy|safetensors|采样器|工作流|扩散|生图|出图|缺模型|模型下载', re.I),
    'plugin': re.compile(r'插件|扩展节点|配置型节点|自定义.{0,8}(?:节点|界面|表单)|新.{0,5}节点|创建.{0,8}节点|host\.|worker|extension|plugin|节点包|SDK|安装依赖', re.I),
    'dcc': re.compile(r'\bdcc\b|blender|maya|3ds\s*max|houdini|substance|unity|建模|模型资产|投递|导入产物|外部软件', re.I),
}
_DOMAIN_NODE_TYPES = {
    'comfy': {'comfy', 'cliComfy'},
    'plugin': {'extension'},
    'dcc': {'gameModel3d', 'gameModelAsset', 'gameAnimate3d'},
}


@lru_cache(maxsize=6)
def _read_prompt(name):
    return (_PROMPTS / f'{name}.md').read_text(encoding='utf-8').strip()


def _task_domains(prompt, snapshot, server_ids):
    nodes = (snapshot or {}).get('nodes') or ()
    node_types = {node.get('type') for node in nodes if isinstance(node, dict)}
    cues = ' '.join((str(prompt or ''), *(str(server) for server in server_ids or ())))
    for name, pattern in _DOMAIN_HINTS.items():
        if _DOMAIN_NODE_TYPES[name] & node_types or pattern.search(cues):
            yield name


def canvas_system_prompt(node_types, *, prompt='', snapshot=None, server_ids=(), system=None):
    blocks = [system or _read_prompt('base')]
    if not system or snapshot is not None:
        blocks += [_read_prompt('canvas'), '节点类型如下：' + json.dumps(node_types, ensure_ascii=False)]
    blocks.extend(_read_prompt(name) for name in _task_domains(prompt, snapshot, server_ids))
    blocks.append(_read_prompt('safety'))
    return '\n\n'.join(blocks)


def insert_before_canvas_safety(system, instruction):
    suffix = '\n\n' + _read_prompt('safety')
    if system.endswith(suffix):
        return system[:-len(suffix)] + '\n\n' + instruction + suffix
    return system + '\n\n' + instruction
