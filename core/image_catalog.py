"""生图模型目录：同一模型挂多条渠道时的排序、置顶与自动跳转。

分工：
    core/model_names.group_models() —— 只判断「谁和谁是同一个模型」；
    本模块                          —— 再补上「先试哪条、失败了换谁」。

优先级：用户置顶渠道 > 用户排序 > 可用 > 未冷却 > 目录顺序。
偏好落盘到 user_data/image_model_prefs.json；冷却只放内存，进程重启即清空
（宁可多试一次，也不要因为一次限流把某个渠道永久拉黑）。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List

from core import model_names
from core.model_availability_contract import KEYLESS_PROTOCOLS

PREF_FILE = "image_model_prefs.json"
PREF_VERSION = 1
# 一次生图最多换几条渠道。网页端模型动辄几分钟，试太多条只会让用户干等。
MAX_ATTEMPTS = int(os.getenv("ISLECHAIN_IMAGE_ROUTE_ATTEMPTS", "3"))
# 渠道失败后的冷却时长：这段时间里排序把它排到后面，但仍可手动指定。
COOLDOWN_SECONDS = float(os.getenv("ISLECHAIN_IMAGE_ROUTE_COOLDOWN", "300"))

_cooldown: Dict[str, float] = {}


def channel_key(provider_id: str, model: str) -> str:
    return f"{str(provider_id or '').strip()}/{str(model or '').strip()}".strip("/")


def _empty_prefs() -> Dict[str, Any]:
    return {"version": PREF_VERSION, "order": [], "pins": {}, "routes": {}, "disabled": []}


def load_prefs(ctx) -> Dict[str, Any]:
    """读用户偏好；文件坏了就当没设置过，不能阻断生图。"""
    path = os.path.join(ctx.USER_DATA_DIR, PREF_FILE)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return _empty_prefs()
    if not isinstance(data, dict):
        return _empty_prefs()
    order = [str(item) for item in (data.get("order") or []) if str(item or "").strip()]
    pins = {}
    raw_pins = data.get("pins")
    if isinstance(raw_pins, dict):
        for key, value in raw_pins.items():
            if str(key or "").strip() and str(value or "").strip():
                pins[str(key).strip()] = str(value).strip()
    routes = {}
    raw_routes = data.get("routes")
    if isinstance(raw_routes, dict):
        for key, value in raw_routes.items():
            if not str(key or "").strip() or not isinstance(value, list):
                continue
            channels = [str(item).strip() for item in value if str(item or "").strip()]
            if channels:
                routes[str(key).strip()] = channels[:20]
    disabled = [str(item) for item in (data.get("disabled") or []) if str(item or "").strip()]
    return {"version": PREF_VERSION, "order": order[:500], "pins": pins, "routes": routes, "disabled": disabled[:500]}


def save_prefs(ctx, order=None, pins=None, routes=None, disabled=None) -> Dict[str, Any]:
    current = load_prefs(ctx)
    if order is not None:
        current["order"] = [str(item) for item in order if str(item or "").strip()][:500]
    if pins is not None:
        current["pins"] = {
            str(key).strip(): str(value).strip()
            for key, value in pins.items()
            if str(key or "").strip() and str(value or "").strip()
        }
    if routes is not None:
        current["routes"] = {
            str(key).strip(): [str(item).strip() for item in value if str(item or "").strip()][:20]
            for key, value in routes.items()
            if str(key or "").strip() and isinstance(value, list)
        }
    if disabled is not None:
        current["disabled"] = [str(item).strip() for item in disabled if str(item or "").strip()][:500]
    path = os.path.join(ctx.USER_DATA_DIR, PREF_FILE)
    ctx.atomic_write_json(path, current, ensure_ascii=False, indent=2)
    return current


def mark_failed(provider_id: str, model: str, seconds: float = None) -> None:
    _cooldown[channel_key(provider_id, model)] = time.time() + float(
        COOLDOWN_SECONDS if seconds is None else seconds
    )


def mark_ok(provider_id: str, model: str) -> None:
    _cooldown.pop(channel_key(provider_id, model), None)


def cooldown_left(provider_id: str, model: str, now: float = None) -> float:
    now = time.time() if now is None else now
    left = _cooldown.get(channel_key(provider_id, model), 0.0) - now
    return round(left, 1) if left > 0 else 0.0


def reset_cooldowns() -> None:
    _cooldown.clear()


def _channel_health(provider, snapshot, model, now, kind: str = "image"):
    """返回 (ready, reason, state)。

    state 给前端点子上色用，三态：
      ok    可用（绿）
      off   用户自己关掉或没配 Key（灰）——不是故障
      error 连不上 / 上游报错 / 冷却中（红）
    缺失的可用性条目一律当作未知放行，绝不误杀。
    """
    pid = str(provider.get("id") or "")
    protocol = str(provider.get("protocol") or "openai").lower()
    if provider.get("enabled") is False:
        return False, "平台已关闭", "off"
    if provider.get("has_key") is False and protocol not in KEYLESS_PROTOCOLS:
        return False, "未配置 API Key", "off"
    snapshot = snapshot or {}
    key = f"{kind}:{pid}/{model}"
    if key in set(snapshot.get("overrides") or []):
        return True, "", "ok"
    entries = snapshot.get("entries") or {}
    entry = entries.get(key)
    if isinstance(entry, dict) and entry.get("available") is False:
        return False, str(entry.get("reason") or "上游不可用"), "error"
    if not entry:
        provider_entry = entries.get(f"provider:{pid}")
        if isinstance(provider_entry, dict) and provider_entry.get("available") is False:
            return False, str(provider_entry.get("reason") or "渠道不可用"), "error"
    return True, "", "ok"


def build_catalog(providers, snapshot=None, prefs=None, now: float = None, kind: str = "image") -> List[Dict[str, Any]]:
    """按模型聚合的目录；每个模型带着它所有渠道的健康状态与尝试顺序。"""
    now = time.time() if now is None else now
    prefs = prefs or _empty_prefs()
    pins = prefs.get("pins") or {}
    by_id = {str(p.get("id") or ""): p for p in (providers or [])}
    groups = model_names.group_models(providers, kind)
    order_index = {str(key): index for index, key in enumerate(prefs.get("order") or [])}
    disabled = set(prefs.get("disabled") or [])

    catalog = []
    for group in groups:
        routes = []
        for route in group.get("routes") or []:
            provider = by_id.get(route.get("providerId")) or {}
            model = route.get("upstreamModel") or ""
            ready, reason, state = _channel_health(provider, snapshot, model, now, kind)
            left = cooldown_left(route.get("providerId"), model, now)
            if left > 0:
                ready = False
                state = "error"
                reason = reason or "刚失败过，冷却中"
            routes.append({
                "channel": channel_key(route.get("providerId"), model),
                "providerId": route.get("providerId") or "",
                "providerName": route.get("providerName") or route.get("providerId") or "",
                "upstreamModel": model,
                "label": route.get("label") or model,
                "protocol": str(provider.get("protocol") or "openai"),
                "ready": bool(ready),
                "state": state,
                "reason": "" if ready else (reason or "不可用"),
                "cooldown": left,
            })
        # 平台/模型被删掉后这里就不会再有渠道，整条模型不该继续留在列表里
        if not routes:
            continue
        pinned = str(pins.get(group["id"]) or "")
        channel_order = {
            str(pid): index
            for index, pid in enumerate((prefs.get("routes") or {}).get(group["id"]) or [])
        }
        routes.sort(key=lambda item: (
            0 if pinned and item["providerId"] == pinned else 1,
            channel_order.get(item["providerId"], 999),
            0 if item["ready"] else 1,
            0 if not item["cooldown"] else 1,
            item["providerId"],
            item["upstreamModel"],
        ))
        catalog.append({
            "id": group["id"],
            "kind": kind,
            "label": group["label"],
            "routes": routes,
            "readyCount": sum(1 for item in routes if item["ready"]),
            "channelCount": len(routes),
            "pinned": pinned,
            "enabled": group["id"] not in disabled,
            "preferred": next((item for item in routes if item["ready"]), routes[0] if routes else None),
        })

    catalog.sort(key=lambda item: (
        0 if item["pinned"] else 1,
        order_index.get(item["id"], 10_000),
        0 if item["readyCount"] else 1,
        item["label"].lower(),
    ))
    return catalog


def route_plan(model_key: str, providers, snapshot=None, prefs=None, limit: int = None) -> List[Dict[str, str]]:
    """给一个模型键排出尝试顺序：可用的在前，冷却/不可用的留作兜底。"""
    key = str(model_key or "").strip()
    if not key:
        return []
    limit = MAX_ATTEMPTS if limit is None else max(1, int(limit))
    for group in build_catalog(providers, snapshot, prefs):
        if group["id"] != key:
            continue
        if group.get("enabled") is False:
            # 用户关掉的模型不允许被自动挑中
            return []
        routes = [item for item in group["routes"] if item["providerId"]]
        routes.sort(key=lambda item: (0 if item["ready"] else 1, item["cooldown"],))
        return [
            {"modelKey": group["id"], "providerId": item["providerId"], "upstreamModel": item["upstreamModel"]}
            for item in routes[:limit]
        ]
    return []


def find_group(catalog, model_key: str):
    key = str(model_key or "").strip()
    for group in catalog or []:
        if group.get("id") == key:
            return group
    return None


RUNNING_KINDS = ("image", "video", "chat", "translate")


def runtime_order(providers, prefs=None, kind: str = "image") -> List[Dict[str, Any]]:
    """扁平渠道顺序：模型按用户设置排，模型内渠道按用户设置排。

    只把「用户开着的模型」返回，前端菜单直接照这个顺序渲染即可，
    不需要自己再猜 order/disabled/routes 三份偏好。
    """
    ordered = []
    for index, group in enumerate(build_catalog(providers, None, prefs, kind=kind)):
        if group.get("enabled") is False:
            continue
        for route_index, route in enumerate(group.get("routes") or []):
            ordered.append({
                "model": group["id"],
                "label": group["label"],
                "kind": kind,
                "modelIndex": index,
                "routeIndex": route_index,
                "providerId": route.get("providerId") or "",
                "providerName": route.get("providerName") or "",
                "upstreamModel": route.get("upstreamModel") or "",
                "channelLabel": route.get("label") or "",
            })
    return ordered


def apply_runtime_order(providers, prefs=None, kinds=("image", "video", "chat")):
    """把用户的模型顺序/开关/渠道顺序落到「运行时平台视图」。

    设置页读的是原始 /api/providers（要能看到被关掉的模型才好重新打开），
    而画布、对话、生成工作台等读 /api/config，这里给它们的是一份已排序、
    已剔除关闭模型的副本。返回 (providers, orders)。
    """
    field_of = {"image": "image_models", "video": "video_models", "chat": "chat_models"}
    orders = {}
    ranks = {}
    for kind in kinds:
        ordered = runtime_order(providers, prefs, kind)
        orders[kind] = ordered
        rank = {}
        for item in ordered:
            key = (item["providerId"], item["upstreamModel"])
            rank.setdefault(key, (item["modelIndex"], item["routeIndex"]))
        ranks[kind] = rank

    result = []
    for provider in providers or []:
        pid = str(provider.get("id") or "")
        copy = dict(provider)
        for kind in kinds:
            field = field_of[kind]
            models = []
            for model in provider.get(field) or []:
                model = str(model or "").strip()
                if not model:
                    continue
                if (pid, model) in ranks[kind]:
                    models.append(model)
            seen = set()
            unique = []
            for model in models:
                if model not in seen:
                    seen.add(model)
                    unique.append(model)
            unique.sort(key=lambda item: ranks[kind].get((pid, item), (10_000, 10_000)))
            copy[field] = unique
        result.append(copy)

    # 平台用「生图排名」统一排序：一份平台数组要同时服务三类菜单，
    # 按生图（最常用）的模型排名排平台，各平台内的模型顺序再按各自 kind 排。
    primary = kinds[0] if kinds else "image"
    field_primary = field_of.get(primary, "image_models")
    result.sort(key=lambda provider: min(
        [ranks[primary].get((str(provider.get("id") or ""), str(model)), (10_000, 10_000))[0]
         for model in provider.get(field_primary) or []] or [10_000],
    ))
    return result, orders
