"""text_translate capability: reuse the /api/translate channel from the chat.

The route already owns channel choice (Baidu API or the configured AI provider),
credentials and the prompt cache, so this adapter only maps arguments and turns
the route's `{success, result}` shape into a tool result. Text does leave the
machine for whichever channel the user configured — the manifest says so.
"""
from __future__ import annotations

from core.agent_contracts import RiskLevel, SideEffect

LANG = ('zh', 'en', 'ja', 'ko', 'fr', 'de', 'es', 'pt', 'ru', 'ar', 'th', 'vi')

MANIFEST = {
    'name': 'text_translate',
    'label': '翻译',
    'one_liner': '文本翻译（十几语种）',
    'description': '把一段文本翻译成另一种语言，支持中英日韩法德西葡俄阿泰越。走你在设置里配置的翻译渠道（百度翻译或 AI 模型），文本会发送到该渠道，不落产物文件。',
    'parameters': {
        'type': 'object',
        'properties': {
            'text': {'type': 'string', 'minLength': 1, 'maxLength': 4000, 'description': '要翻译的原文'},
            'from': {'type': 'string', 'enum': list(LANG), 'default': 'zh', 'description': '源语言'},
            'to': {'type': 'string', 'enum': list(LANG), 'default': 'en', 'description': '目标语言'},
        },
        'required': ['text'],
        'additionalProperties': False,
    },
    'risk': RiskLevel.MUTATING,
    'side_effect': SideEffect.NONE,
    'may_upload_offsite': True,
    'cost_note': '按你在设置里配置的渠道计费（百度翻译或你自己的 API 额度）',
    'needs_image': False,
    'timeout_ms': 60000,
    'idempotency': 'by_text_hash',
}


def _channel():
    """Import the translate route after `main`, the order the app itself uses.

    `routers.translate` imports `main` at module level, so importing it first
    (as a standalone test would) hits a half-built module. `routers` shadows the
    module with its router object, hence import_module.
    """
    import importlib

    import main  # noqa: F401
    return importlib.import_module('routers.translate')


async def execute(arguments: dict, context) -> dict:
    text = str(arguments.get('text') or '').strip()
    if not text:
        return {'error': '缺少 text：请传要翻译的原文', 'code': 'bad_text'}
    source = str(arguments.get('from') or 'zh')
    target = str(arguments.get('to') or 'en')
    if source not in LANG or target not in LANG:
        return {'error': f'不支持的语言：{source} or {target}', 'code': 'bad_language'}
    if source == target:
        return {'text': text, 'from': source, 'to': target, 'note': '源语言与目标语言相同，原文返回'}
    try:
        result = await _channel().translate_text({'text': text, 'direction': f'{source}2{target}'})
    except Exception as exc:  # a channel outage must read as a failure, not a traceback
        return {'error': f'翻译失败：{exc}', 'code': 'translate_failed'}
    if not result.get('success'):
        return {'error': result.get('error') or '翻译失败，请检查翻译设置', 'code': 'translate_failed'}
    return {'text': result.get('result') or '', 'from': source, 'to': target,
            'chars': len(text)}
