"""模型名归一化与自动显示名。

背景：一个渠道的模型 ID 常常是「平台前缀/模型名」（bt_gpt_image/gpt-image-2），
各家写法还不统一（gpt_image_2、nano-banana、seedream-5.0-flash）。
以前要在设置页逐条手填显示名，这里把「同一个模型」的多种写法收敛成规范 ID，
并给一个能直接展示的名字；同一个规范 ID 也就是后续「一个模型挂多条通道」的分组键。

只做纯字符串处理，不读配置、不联网，方便前端/后端共用同一套规则（后端算好下发给前端）。
"""

from __future__ import annotations

import re

# 平台段 → 展示名。出现在 ID 前缀（bt_gpt_image/...）或 default 型 ID（yuanbao/default）里。
PLATFORM_LABELS = {
    "bt_gpt_image": "BT",
    "bt_nano_banana": "BT",
    "doubao": "豆包",
    "volcengine": "火山",
    "volc": "火山",
    "yuanbao": "元宝",
    "jimeng": "即梦",
    "modelscope": "魔搭",
    "runninghub": "RunningHub",
    "gemini": "Gemini",
    "openai": "OpenAI",
    "codex": "Codex",
    "kimi": "Kimi",
    "qwen": "通义",
    "deepseek": "DeepSeek",
}

# 家族规则：正则 → (家族键, 展示前缀)。命中后 canonical 用「家族键 + 变体」。
FAMILY_RULES = [
    (r"^gpt[-_ ]?image[-_ ]?(\d+(?:[.\-_]\d+)*)(?:[-_ ]?(all|mini|pro|high|hd|low))?$", "gpt-image", "GPT Image"),
    (r"^nano[-_ ]?banana(?:[-_ ]?(2|pro|flash|2pro))?$", "nano-banana", "Nano Banana"),
    (r"^seedream[-_ ]?(\d+(?:[.\-_]\d+)*)(?:[-_ ]?(flash|pro|lite|turbo))?$", "seedream", "Seedream"),
    (r"^seededit[-_ ]?(\d+(?:[.\-_]\d+)*)$", "seededit", "SeedEdit"),
    (r"^flux[-_ ]?(\d+(?:[.\-_]\d+)*)?(?:[-_ ]?(pro|dev|schnell|kontext|krea))?$", "flux", "FLUX"),
    (r"^stable[-_ ]?diffusion[-_ ]?(\d+(?:[.\-_]\d+)*)?$", "stable-diffusion", "Stable Diffusion"),
    (r"^sdxl(?:[-_ ]?(turbo|lightning))?$", "sdxl", "SDXL"),
    (r"^qwen[-_ ]?image(?:[-_ ]?(edit|plus|max))?$", "qwen-image", "Qwen Image"),
    (r"^jimeng[-_ ]?image[-_ ]?(\d+k?)$", "jimeng-image", "即梦"),
    (r"^seedance[-_ ]?(\d+(?:[.\-_]\d+)*)(?:[-_ ]?(mini|fast|pro|lite))?$", "seedance", "Seedance"),
    (r"^agnes[-_ ]?image[-_ ]?(\d+(?:[.\-_]\d+)*)(?:[-_ ]?(flash|pro|mini))?$", "agnes-image", "Agnes Image"),
    (r"^agnes[-_ ]?video[-_ ]?(\d+(?:[.\-_]\d+)*)(?:[-_ ]?(flash|pro|mini))?$", "agnes-video", "Agnes Video"),
    (r"^doubao[-_ ]?seedream[-_ ]?(\d+(?:[.\-_]\d+)*)$", "seedream", "Seedream"),
]

VARIANT_LABELS = {
    "all": "All",
    "mini": "Mini",
    "fast": "Fast",
    "pro": "Pro",
    "high": "High",
    "hd": "HD",
    "low": "Low",
    "flash": "Flash",
    "lite": "Lite",
    "turbo": "Turbo",
    "dev": "Dev",
    "schnell": "Schnell",
    "kontext": "Kontext",
    "krea": "Krea",
    "edit": "Edit",
    "plus": "Plus",
    "max": "Max",
    "2pro": "2 Pro",
}

_DEFAULT_TOKENS = {"default", "auto"}
_KIND_TOKENS = {"text": "文本", "chat": "文本", "video": "视频", "image": "图片"}


def split_model_id(model_id: str) -> tuple[str, str]:
    """拆成 (平台段, 模型段)。`bt_gpt_image/gpt-image-2` → ('bt_gpt_image', 'gpt-image-2')。"""
    raw = str(model_id or "").strip()
    if not raw:
        return "", ""
    if "/" in raw:
        platform, _, model = raw.partition("/")
        return platform.strip().lower(), model.strip()
    return "", raw


def _clean(value: str) -> str:
    return re.sub(r"[\s_]+", "-", str(value or "").strip().lower()).strip("-")


def _normalize_numbers(text: str) -> str:
    """gpt-image-2-5 → gpt-image-2.5：把结尾的 -数字 收成 .数字，避免版本被当成后缀。"""
    return re.sub(r"(?<=\d)-(?=\d)", ".", text)


def _split_variant(numbers: str, suffix: str) -> tuple[str, str]:
    """有的规则把变体写在第 1 组（nano-banana-pro、sdxl-turbo），这里统一拆成（版本号, 变体）。"""
    numbers = _clean(numbers)
    suffix = _clean(suffix)
    if numbers and re.search(r"[a-z]", numbers):
        numbers, suffix = "", suffix or numbers
    return numbers, suffix


def _pretty_numbers(numbers: str) -> str:
    value = _normalize_numbers(numbers or "")
    if value.endswith("k"):
        return value[:-1] + "K"
    return value


def canonical_id(model_id: str) -> str:
    """规范 ID：小写、去平台前缀、下划线转连字符、同族收敛。用于跨渠道归并同一模型。"""
    platform, model = split_model_id(model_id)
    body = _clean(model)
    if not body:
        return ""
    body = _normalize_numbers(body)
    if body in _DEFAULT_TOKENS or body in _KIND_TOKENS:
        return f"{platform or 'default'}-{body}"
    for pattern, family, _label in FAMILY_RULES:
        match = re.match(pattern, body)
        if not match:
            continue
        numbers = match.group(1) if match.groups() else ""
        suffix = match.group(2) if len(match.groups()) > 1 else ""
        numbers, suffix = _split_variant(numbers, suffix)
        parts = [family]
        if numbers:
            parts.append(_pretty_numbers(numbers))
        if suffix:
            parts.append(suffix)
        return "-".join(part for part in parts if part)
    return body


def suggest_label(model_id: str) -> str:
    """给一个可以直接显示的名字；认不出来就退回模型段原文，不做花哨改写。"""
    platform, model = split_model_id(model_id)
    body = _clean(model)
    if not body:
        return ""
    if body in _DEFAULT_TOKENS or body in _KIND_TOKENS:
        name = PLATFORM_LABELS.get(platform, platform.replace("_", " ").title() if platform else "")
        tail = _KIND_TOKENS.get(body, "默认")
        return f"{name} · {tail}" if name else str(model or "").strip()
    flat = _normalize_numbers(body)
    for pattern, family, label in FAMILY_RULES:
        match = re.match(pattern, flat)
        if not match:
            continue
        numbers = match.group(1) if match.groups() else ""
        suffix = match.group(2) if len(match.groups()) > 1 else ""
        numbers, suffix = _split_variant(numbers, suffix)
        head = f"{label} {_pretty_numbers(numbers)}".strip() if numbers else label
        tail = VARIANT_LABELS.get(suffix, suffix.title() if suffix else "")
        return f"{head} {tail}".strip()
    return str(model or "").strip()


def auto_labels(models) -> dict:
    """{原始模型 ID: 自动显示名}，只给确实算出名字的项。"""
    labels = {}
    for model in models or []:
        model = str(model or "").strip()
        if not model:
            continue
        labels[model] = suggest_label(model)
    return labels


def group_models(providers, kind: str = "image"):
    """把多个渠道里同一个模型聚成一条，返回按规范 ID 排序的目录。

    输出结构（P1 只读，do not 落盘）：
        [{"id": canonical, "label": 展示名, "routes": [
            {"providerId", "providerName", "upstreamModel", "label"}]}]
    """
    field = {
        "image": "image_models",
        "chat": "chat_models",
        "video": "video_models",
        # 翻译直接复用各平台的对话模型，只是排序/开关单独存一套
        "translate": "chat_models",
    }.get(kind, "image_models")
    groups = {}
    order = []
    for provider in providers or []:
        if provider.get("enabled") is False:
            continue
        overrides = provider.get("model_labels") or {}
        auto = provider.get("model_labels_auto") or {}
        for model in provider.get(field) or []:
            model = str(model or "").strip()
            if not model:
                continue
            canonical = canonical_id(model) or model
            group = groups.get(canonical)
            if group is None:
                group = groups[canonical] = {
                    "id": canonical,
                    "label": suggest_label(model),
                    "routes": [],
                }
                order.append(canonical)
            label = str(overrides.get(model) or auto.get(model) or suggest_label(model) or model).strip()
            group["routes"].append({
                "providerId": provider.get("id") or "",
                "providerName": provider.get("name") or provider.get("id") or "",
                "upstreamModel": model,
                "label": label,
            })
    result = [groups[key] for key in order]
    result.sort(key=lambda item: (item["label"].lower(), item["id"]))
    return result
