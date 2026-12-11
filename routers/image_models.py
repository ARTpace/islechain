"""生图模型目录：前端「选模型」用，后端生成时也读同一套排序。

只暴露聚合结果、健康状态和用户偏好，不碰生图本身；真正生成走 /api/canvas-image-tasks
（payload 里带 model_key 就自动挑渠道并失败跳过）。
"""

from typing import Dict, List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

import main as _main
from core import image_catalog, model_availability

router = APIRouter()


class PrefsPayload(BaseModel):
    order: Optional[List[str]] = None
    pins: Optional[Dict[str, str]] = None
    routes: Optional[Dict[str, List[str]]] = None
    disabled: Optional[List[str]] = None


async def _build(refresh: bool = False, kind: str = "image"):
    if refresh:
        model_availability.invalidate()
    providers = [_main.public_provider(item) for item in _main.load_api_providers()]
    snapshot = await model_availability.get_snapshot(_main, force=refresh)
    prefs = image_catalog.load_prefs(_main)
    return image_catalog.build_catalog(providers, snapshot, prefs, kind=kind), prefs, snapshot


def _payload(models, prefs, snapshot):
    return {
        "models": models,
        "order": prefs.get("order") or [],
        "pins": prefs.get("pins") or {},
        "routes": prefs.get("routes") or {},
        "disabled": prefs.get("disabled") or [],
        "checkedAt": (snapshot or {}).get("checked_at"),
        "maxAttempts": image_catalog.MAX_ATTEMPTS,
        "cooldownSeconds": image_catalog.COOLDOWN_SECONDS,
    }


@router.get("/api/image-models")
async def list_image_models(refresh: bool = False, kind: str = "image"):
    models, prefs, snapshot = await _build(refresh, kind)
    return _payload(models, prefs, snapshot)


@router.get("/api/model-catalog")
async def list_model_catalog(refresh: bool = False):
    """一次返回生图 / 视频 / 文本 / 翻译四类模型分组，设置页按类型卡片展示。"""
    kinds = []
    prefs = None
    snapshot = None
    for kind, label in (
        ("image", "生图模型"),
        ("video", "视频模型"),
        ("chat", "文本模型"),
        ("translate", "翻译模型"),
    ):
        models, prefs, snapshot = await _build(refresh and not kinds, kind)
        kinds.append({"kind": kind, "label": label, "models": models})
    payload = _payload([], prefs or {}, snapshot or {})
    payload.pop("models", None)
    payload["kinds"] = kinds
    return payload


@router.put("/api/image-models/prefs")
async def save_image_model_prefs(payload: PrefsPayload):
    prefs = image_catalog.save_prefs(_main, order=payload.order, pins=payload.pins, routes=payload.routes, disabled=payload.disabled)
    models, prefs, snapshot = await _build(False)
    return _payload(models, prefs, snapshot)
