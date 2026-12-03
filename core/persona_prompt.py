"""角色形象提示词生成：固定风格壳 + 角色数据填充。

输入 persona 记录 + look 配色 + 种族，输出一段可直接喂给图片模型的提示词。
所有「写死」的东西集中在这里（STYLE / NEGATIVE），角色相关的部分由字段推导，
这样 89 个角色的出图能保持同一套美术标准。
"""
from __future__ import annotations

# —— 固定风格壳：按风格预设切换，同风格内任何角色都不改 ——
STYLES = {
    "pixel": {
        "style": (
            "pixel art character sprite, chibi proportions (head about 1/2 of body height), "
            "front view, standing, centered, transparent background, "
            "16-color limited palette, hard pixel edges, no anti-aliasing, no dithering noise, "
            "1-pixel dark outline, 3-tone shading per material, "
            "cute 16-bit JRPG avatar style, chunky readable silhouette"
        ),
        "negative": (
            "no text, no letters, no watermark, no frame, no border, no background scenery, "
            "no ground shadow, no gradient, no photorealistic, no 3d render, no blur, no extra limbs"
        ),
    },
    # 参考图风格：手游 chibi 立绘贴纸（粗暖棕描边 + 平涂 + 深灰底 + 椭圆投影）
    "sticker": {
        "style": (
            "chibi character sticker illustration, 3.5 heads tall, big head small body, "
            "full body front view, standing slightly 3/4, "
            "thick uniform warm dark-brown outline (about 3px, same color everywhere), "
            "flat cel-shaded fill with one soft shading tone per material, "
            "soft airbrushed cheek blush, simple minimal facial features "
            "(small dark eyes, tiny open smiling mouth), "
            "plain dark neutral grey background (#3c3c3c), "
            "small soft elliptical drop shadow under the feet, "
            "clean vector-like anime chibi sticker art, mobile game character portrait"
        ),
        "negative": (
            "no text, no letters, no watermark, no frame, no border, no background scenery, "
            "no pixel art, no dithering, no glossy highlights, no gradients on clothing, "
            "no photorealistic, no 3d render, no busy costume details, no extra limbs, no cropping"
        ),
    },
}
DEFAULT_STYLE = "sticker"
STYLE = STYLES["pixel"]["style"]
NEGATIVE = STYLES["pixel"]["negative"]

# —— 关键词 → 视觉符号：技能/职责文本里命中就用 ——
ROLE_HINTS = [
    (("美术", "配色", "风格", "art", "style"), "holding a color swatch board and a stylus"),
    (("3d", "建模", "模型", "材质", "model"), "holding a small 3d cube in one hand"),
    (("程序", "代码", "工程", "code", "engineer"), "holding a small tablet with glowing screen"),
    (("摄影", "镜头", "运镜", "camera", "shot"), "holding a small camera"),
    (("策划", "玩法", "关卡", "design", "level"), "holding a notebook and pencil"),
    (("音频", "音乐", "音效", "audio", "sound"), "wearing headphones around the neck"),
    (("文案", "写作", "剧本", "writer", "story"), "holding a folded paper script"),
    (("测试", "验收", "qa", "test"), "holding a clipboard with checkmarks"),
]

MOOD_HINTS = [
    (("严谨", "标准", "验收", "规范"), "calm, focused, confident expression"),
    (("创意", "灵感", "发散"), "bright curious expression, slight smile"),
    (("协作", "沟通", "对齐"), "friendly open expression, warm smile"),
]

SPECIES_TEXT = {
    "human": "human character",
    "cat": "cat-eared humanoid character with a small tail",
    "fox": "fox-eared humanoid character with a fluffy tail",
    "rabbit": "rabbit-eared humanoid character with a small round tail",
    "panda": "panda character with round black ears and black eye patches",
    "bear": "bear character with round ears and a soft muzzle",
}

HAT_TEXT = {
    "none": "",
    "beret": ", wearing a beret",
    "goggles": ", wearing goggles on the forehead",
    "cap": ", wearing a baseball cap",
    "bun": ", hair tied in a bun",
}

PROP_TEXT = {
    "none": "",
    "wrench": ", holding a wrench",
    "brush": ", holding a paintbrush",
    "tablet": ", holding a tablet",
    "cube": ", holding a cube",
    "camera": ", holding a camera",
    "leaf": ", holding a leaf",
}


def _first_match(text: str, table, fallback: str) -> str:
    low = (text or "").lower()
    for keys, phrase in table:
        if any(k in low for k in keys):
            return phrase
    return fallback


def build_persona_prompt(persona: dict, look: dict, style: str = DEFAULT_STYLE) -> str:
    preset = STYLES.get(style) or STYLES[DEFAULT_STYLE]
    name = str(persona.get("name") or "助手").strip()
    desc = str(persona.get("description") or "").strip()
    duty = str(persona.get("prompt") or "")[:400]
    blob = f"{name} {desc} {duty}"

    species = look.get("species") or "human"
    # 先用「名字 + 简介」判断职业道具，命中不了才退到长职责文本，避免长文本里的
    # 无关词（比如提到"镜头"）把道具带偏
    head = f"{name} {desc}"
    action = _first_match(head, ROLE_HINTS, "")
    if not action:
        action = _first_match(duty, ROLE_HINTS, "standing with hands relaxed at sides")
    mood = _first_match(head, MOOD_HINTS, "") or _first_match(
        duty, MOOD_HINTS, "calm friendly expression")
    outfit = {
        "pixel": "work jacket in {shirt} with {accent} trim, trousers in {pants}",
        "sticker": "short cape / jacket in {shirt} with {accent} accents over trousers in {pants}",
    }.get(style, "work jacket in {shirt} with {accent} trim, trousers in {pants}")

    parts = [
        preset["style"] + ".",
        f"Character: {SPECIES_TEXT.get(species, 'human character')}, a game studio {name}.",
    ]
    if desc:
        parts.append(f"Role summary: {desc}.")
    parts.append(f"Pose: {action}.")
    parts.append(
        ("Outfit: " + outfit + ", hair {hair}, skin {skin}.").format(
            shirt=look.get("shirt", "#5b7c65"),
            accent=look.get("accent", "#e09f5a"),
            pants=look.get("pants", "#3b4252"),
            hair=look.get("hair", "#8a623c"),
            skin=look.get("skin", "#f3d1b0"),
        )
    )
    parts.append(f"Face: {mood}.")
    extras = HAT_TEXT.get(look.get("hat") or "none", "") + PROP_TEXT.get(look.get("prop") or "none", "")
    prop_noun = PROP_TEXT.get(look.get("prop") or "none", "").replace(", holding a ", "").strip()
    if prop_noun and prop_noun in action:
        extras = HAT_TEXT.get(look.get("hat") or "none", "")
    if extras:
        parts.append("Accessories: " + extras.lstrip(", ") + ".")
    parts.append("Negative: " + preset["negative"] + ".")
    return " ".join(parts)
