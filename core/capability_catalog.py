"""Capability catalog: the only bridge between chat tools and media services.

Four resident tools keep the prompt small: list / get / call / job_status.
Full parameter schemas are fetched on demand, and every execution re-checks the
caller's permission instead of trusting that the catalog entry was hidden.
"""
from __future__ import annotations

import importlib
import pkgutil
import time

from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor, ToolMode

META_TOOLS = ('list_capabilities', 'get_capability', 'call_capability', 'job_status')
PACKAGE = 'tools.capabilities'
_cache: dict | None = None

LIST_SCHEMA = {
    'type': 'object',
    'properties': {
        'query': {'type': 'string', 'maxLength': 120, 'description': '要做什么，例如"去背景"'},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 12, 'default': 8},
    },
    'additionalProperties': False,
}
GET_SCHEMA = {
    'type': 'object',
    'properties': {'name': {'type': 'string', 'maxLength': 64}},
    'required': ['name'],
    'additionalProperties': False,
}
CALL_SCHEMA = {
    'type': 'object',
    'properties': {
        'name': {'type': 'string', 'maxLength': 64},
        'arguments': {'type': 'object'},
        'confirmed': {'type': 'boolean', 'default': False,
                      'description': '只表示模型理解需要确认，不构成授权；服务端仍会校验'},
    },
    'required': ['name', 'arguments'],
    'additionalProperties': False,
}
STATUS_SCHEMA = {
    'type': 'object',
    'properties': {'job_id': {'type': 'string', 'maxLength': 128}},
    'required': ['job_id'],
    'additionalProperties': False,
}


class CapabilityError(RuntimeError):
    code = 'capability_failed'


class UnknownCapability(CapabilityError):
    code = 'unknown_capability'


class CapabilityDenied(CapabilityError):
    code = 'capability_denied'


def _load() -> dict[str, dict]:
    """Import every module under tools/capabilities that declares MANIFEST."""
    global _cache
    if _cache is not None:
        return _cache
    found: dict[str, dict] = {}
    try:
        package = importlib.import_module(PACKAGE)
    except ImportError:
        _cache = found
        return found
    for info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f'{PACKAGE}.{info.name}')
        manifest = getattr(module, 'MANIFEST', None)
        if not isinstance(manifest, dict) or not manifest.get('name'):
            continue
        found[manifest['name']] = {**manifest, 'module': module}
    _cache = found
    return found


def reload_capabilities() -> dict[str, dict]:
    global _cache
    _cache = None
    return _load()


def _registry() -> dict[str, dict]:
    return _load()


def enabled(name: str, policy) -> bool:
    """`allowed_tools` is an allowlist (see core/agent_policy.py), not a denylist."""
    if name not in _registry():
        return False
    if policy is None:
        return True
    if not (getattr(policy, 'restrict_tools', False) or getattr(policy, 'allowed_tools', frozenset())):
        return True
    return name in (policy.allowed_tools or frozenset())


def meta_enabled(policy) -> bool:
    if policy is None:
        return True
    if not (getattr(policy, 'restrict_tools', False) or getattr(policy, 'allowed_tools', frozenset())):
        return True
    allowed = policy.allowed_tools or frozenset()
    return bool(set(META_TOOLS) & set(allowed)) or any(enabled(name, policy) for name in _registry())


def _visible(policy) -> list[dict]:
    return [item for name, item in _registry().items() if enabled(name, policy)]


def _entry(item: dict) -> dict:
    return {'name': item['name'], 'one_liner': item['one_liner'],
            'needs_image': bool(item.get('needs_image', True)),
            'cost': item.get('cost') or ('paid' if item.get('risk') == RiskLevel.EXTERNAL_PAID else 'free')}


def _score(query: str, item: dict) -> int:
    text = ' '.join(str(item.get(key) or '') for key in ('name', 'one_liner', 'description')).lower()
    probe = (query or '').strip().lower()
    if not probe:
        return 1
    if probe in text:
        return 10
    return sum(1 for index in range(max(1, len(probe) - 1)) if probe[index:index + 2] in text)


def list_capabilities(query: str = '', limit: int = 8, policy=None) -> dict:
    items = _visible(policy)
    ranked = sorted(items, key=lambda item: (-_score(query, item), item['name']))[:max(1, min(int(limit or 8), 12))]
    return {'capabilities': [_entry(item) for item in ranked],
            'total': len(items),
            'hint': '需要参数时调用 get_capability，再调用 call_capability。'}


def get_capability(name: str, policy=None) -> dict:
    item = _registry().get(name)
    if item is None or not enabled(name, policy):
        raise UnknownCapability('没有这个能力，或当前未开放')
    return {'name': item['name'], 'one_liner': item['one_liner'], 'description': item.get('description', ''),
            'parameters': item.get('parameters') or {'type': 'object', 'properties': {}},
            'risk': str(getattr(item.get('risk'), 'value', item.get('risk'))),
            'may_upload_offsite': bool(item.get('may_upload_offsite')),
            'cost_note': item.get('cost_note', '')}


def describe(policy=None) -> list[dict]:
    """Everything the settings page shows: no allowlist filtering, read-only."""
    items = []
    for name, item in _registry().items():
        items.append({
            'name': name,
            'label': item.get('label') or name,
            'one_liner': item.get('one_liner', ''),
            'description': item.get('description', ''),
            'parameters': item.get('parameters') or {'type': 'object', 'properties': {}},
            'risk': str(getattr(item.get('risk'), 'value', item.get('risk'))),
            'side_effect': str(getattr(item.get('side_effect'), 'value', item.get('side_effect'))),
            'may_upload_offsite': bool(item.get('may_upload_offsite')),
            'cost_note': item.get('cost_note', ''),
            'needs_image': bool(item.get('needs_image', True)),
            'timeout_ms': item.get('timeout_ms'),
            'idempotency': item.get('idempotency', ''),
            'enabled': enabled(name, policy) if policy is not None else True,
        })
    return sorted(items, key=lambda entry: entry['name'])


class Context:
    """What a capability may touch: its owner and a progress emitter."""

    def __init__(self, owner: str, emit=None):
        self.owner = owner or ''
        self._emit = emit

    async def progress(self, message: str, **extra) -> None:
        if self._emit is None:
            return
        await self._emit({'type': 'progress', 'message': message, **extra})


async def call_capability(name: str, arguments: dict, policy=None, owner: str = '', emit=None) -> dict:
    item = _registry().get(name)
    if item is None or not enabled(name, policy):
        raise UnknownCapability('没有这个能力，或当前未开放')
    if item.get('risk') == RiskLevel.DANGEROUS and item.get('side_effect') == SideEffect.IRREVERSIBLE:
        raise CapabilityDenied('该能力不可从对话执行，请在界面里手动操作')
    execute = getattr(item.get('module'), 'execute', None)
    if execute is None:
        raise CapabilityError('能力缺少执行入口')
    started = time.time()
    result = await execute(dict(arguments or {}), Context(owner, emit))
    if isinstance(result, dict):
        result.setdefault('capability', name)
        result['elapsed'] = round(time.time() - started, 2)
    return result


def job_status(job_id: str, owner: str) -> dict:
    from core import agent_jobs
    record = agent_jobs.read(owner, job_id)
    if record is None:
        raise CapabilityError('任务不存在或不属于当前账号')
    record = agent_jobs.expire(record)
    agent_jobs.write(owner, job_id, record)
    return agent_jobs.public(record)


def _spec(name: str, description: str, schema: dict) -> dict:
    return {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}


def tools(policy, owner: str = '', emit=None, timeout_ms: int = 1_280_000):
    """Yield (spec, descriptor) for the four resident tools."""
    if not meta_enabled(policy):
        return

    async def list_handler(arguments):
        try:
            return list_capabilities(arguments.get('query', ''), arguments.get('limit', 8), policy)
        except Exception as exc:
            return {'error': str(exc)}

    async def get_handler(arguments):
        try:
            return get_capability(arguments.get('name', ''), policy)
        except Exception as exc:
            return {'error': str(exc)}

    async def call_handler(arguments):
        name = str(arguments.get('name') or '')
        payload = arguments.get('arguments') if isinstance(arguments.get('arguments'), dict) else {}
        try:
            return await call_capability(name, payload, policy, owner, emit)
        except CapabilityError as exc:
            return {'error': str(exc), 'code': exc.code}
        except Exception as exc:  # never leak a traceback into the conversation
            return {'error': f'执行失败：{exc}', 'code': 'runtime_error'}

    async def status_handler(arguments):
        try:
            return job_status(str(arguments.get('job_id') or ''), owner)
        except Exception as exc:
            return {'error': str(exc)}

    pairs = [
        (_spec('list_capabilities', '列出可调用的能力（按关键词检索，只返回一行摘要）。', LIST_SCHEMA),
         ToolDescriptor(name='list_capabilities', source='builtin', schema=LIST_SCHEMA, handler=list_handler,
                        risk=RiskLevel.READONLY, side_effect=SideEffect.NONE, modes=frozenset(ToolMode),
                        timeout_ms=15000, revision='1')),
        (_spec('get_capability', '取一个能力的完整参数 schema，只在确定要调用时使用。', GET_SCHEMA),
         ToolDescriptor(name='get_capability', source='builtin', schema=GET_SCHEMA, handler=get_handler,
                        risk=RiskLevel.READONLY, side_effect=SideEffect.NONE, modes=frozenset(ToolMode),
                        timeout_ms=15000, revision='1')),
        (_spec('call_capability', '执行一个能力；长任务会原地等待，超时返回 still_running 与 job_id。', CALL_SCHEMA),
         ToolDescriptor(name='call_capability', source='builtin', schema=CALL_SCHEMA, handler=call_handler,
                        risk=RiskLevel.MUTATING, side_effect=SideEffect.REVERSIBLE,
                        modes=frozenset({ToolMode.EXECUTE}), timeout_ms=timeout_ms, revision='1')),
        (_spec('job_status', '查询任务进度与产物，用于超时续查、重开页面或新会话恢复。', STATUS_SCHEMA),
         ToolDescriptor(name='job_status', source='builtin', schema=STATUS_SCHEMA, handler=status_handler,
                        risk=RiskLevel.READONLY, side_effect=SideEffect.NONE, modes=frozenset(ToolMode),
                        timeout_ms=15000, revision='1')),
    ]
    yield from pairs
