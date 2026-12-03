"""Read-only capability catalog for the settings page.

The AI sees the same catalog through four meta tools; this route only exposes it
for humans. No toggles here — enabling or disabling capabilities stays in code.
The page shows a status per capability, so it needs a cheap, safe probe rather
than the model-facing risk/idempotency fields.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

router = APIRouter()
# The page route still submits ComfyUI itself (P2 has not moved it into the service),
# so a backend can be ready without the capability being able to reach it.
CAPABILITY_BACKENDS = {'onnx', 'remote'}


def _image_platform() -> tuple[bool, str]:
    import main
    try:
        providers = main.load_api_providers() or []
    except Exception:
        return False, '读不到平台配置'
    for provider in providers:
        if not (provider.get('image_models') or []):
            continue
        try:
            if main.get_provider_api_key(provider.get('id', '')):
                return True, '已配置生图平台'
        except Exception:
            continue
    return False, '未配置生图平台'


def _translate_channel() -> tuple[bool, str]:
    import main
    try:
        cfg = main.load_translate_config() or {}
    except Exception:
        return False, '读不到翻译配置'
    if str(cfg.get('provider_type') or 'ai') == 'baidu':
        ok = bool(cfg.get('baidu_app_id')) and bool(cfg.get('baidu_secret_key'))
        return (True, '百度翻译已配置') if ok else (False, '未填百度翻译密钥')
    ok = bool(cfg.get('ai_provider_id'))
    return (True, 'AI 翻译已配置') if ok else (False, '未选择翻译模型')


def _state(name: str, backends: list[dict]) -> dict:
    """ready/text for one capability — no network call, no side effect."""
    if name == 'image_cutout':
        usable = [item['id'] for item in backends if item.get('ready') and item.get('capability')]
        return {'ready': True, 'text': '可用 · ' + usable[0]} if usable else {'ready': False, 'text': '后端未就绪'}
    if name == 'image_generate':
        ok, text = _image_platform()
        return {'ready': ok, 'text': text}
    if name == 'text_translate':
        ok, text = _translate_channel()
        return {'ready': ok, 'text': text}
    return {'ready': True, 'text': '本地可用'}


@router.get('/api/capabilities')
async def capability_catalog_view():
    import main
    from core import capability_catalog, cutout_engine
    main.account_dirname()  # authenticated only: the catalog is not public
    items = capability_catalog.describe()
    try:
        state = await asyncio.to_thread(cutout_engine.status)
        backends = state.get('backends') or []
        order = state.get('order') or []
    except Exception:  # a settings page must not fail because one probe did
        backends, order = [], []
    for backend in backends:
        backend['capability'] = backend.get('id') in CAPABILITY_BACKENDS
    for item in items:
        item['state'] = _state(item['name'], backends)
    return {'capabilities': items, 'backends': backends, 'backend_order': order,
            'meta_tools': list(capability_catalog.META_TOOLS)}


@router.get('/api/capabilities/{name}')
async def capability_detail(name: str):
    import main
    from core import capability_catalog, cutout_engine
    main.account_dirname()
    try:
        item = capability_catalog.get_capability(name, policy=None)
    except capability_catalog.UnknownCapability as exc:
        raise HTTPException(404, str(exc)) from exc
    try:
        state = await asyncio.to_thread(cutout_engine.status)
        backends = [{**backend, 'capability': backend.get('id') in CAPABILITY_BACKENDS}
                    for backend in state.get('backends') or []]
    except Exception:
        backends = []
    item['state'] = _state(name, backends)
    return item
