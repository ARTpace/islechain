"""角色视觉身份（visual）的契约与装配。

角色库要融入所有出图工具，所以「这个角色长什么样」只声明一份，
对话生图、画布节点、工具页都从这里取，不各写一套。

字段只加不改：

    visual = {
        "image_prompt": str,      # 长相 / 画风锚定词
        "negative": str,          # 这个角色固定的负面词
        "loras": [{"name": str, "strength": float}],
        "strength": "off" | "soft" | "strict",
    }

参考图与出图模型沿用角色已有的 ref_images / preferred_image_model，
不在这里重复定义，避免两份真相。

strength 语义：
    off     不参与出图，角色只影响文字对话
    soft    只把形象写进对话上下文，让模型自己组织提示词，不改生成参数
    strict  上下文之外还强制拼前缀、合并负面词与 LoRA，模型换了也保持角色长相

**形象只在「点名要这个角色」时才生效**（wants_character）：
配了形象不等于每张图都要出现这个人。写「晨雾山谷古桥村落」就该是风景，
只有说「画砚秋」「画这个角色」「来张立绘」时才把外观、参考图、角色 LoRA
带进这一次生成。默认不注入是硬约束，不是可选项。
"""

VISUAL_STRENGTHS = ('off', 'soft', 'strict')
DEFAULT_STRENGTH = 'soft'

# 点名信号：出现角色名，或明确在要「这个角色本身」。
# 只放强信号词，不放「女孩/人物/主角」这类会误伤的泛词——画场景里的路人不该被当成要素材。
CHARACTER_CUES = (
    '画我', '画她', '画他', '画一下她', '画一下他', '这个角色', '角色本人',
    '立绘', '人设图', '三视图', '表情包', '她的样子', '我的样子', '角色形象',
    '换成她', '换成他', '让她', '让他',
)
MAX_PROMPT = 2000
MAX_NEGATIVE = 1000
MAX_LORAS = 8
MIN_LORA_STRENGTH, MAX_LORA_STRENGTH = 0.0, 2.0

# 卡片导出要带的字段，导入时按同一份清单还原，避免两边漏字段
CARD_FIELDS = ('image_prompt', 'negative', 'loras', 'strength')


def _text(value, limit):
    return str(value or '').strip()[:limit]


def _clean_loras(raw):
    """LoRA 去重保序；同名后出现的覆盖先出现的（用户在界面上后改的算数）。"""
    merged = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            item = {'name': item}
        if not isinstance(item, dict):
            continue
        name = _text(item.get('name'), 120)
        if not name:
            continue
        try:
            strength = float(item.get('strength', 1.0))
        except (TypeError, ValueError):
            strength = 1.0
        strength = min(MAX_LORA_STRENGTH, max(MIN_LORA_STRENGTH, strength))
        merged[name.casefold()] = {'name': name, 'strength': round(strength, 2)}
    return list(merged.values())[:MAX_LORAS]


def normalize_visual(raw):
    """任何来源（旧卡片、手写 JSON、接口参数）都收敛成同一形状。

    永远返回完整 dict，调用方不必判断缺字段；非法值静默降级为默认，
    因为这是配置而不是校验关口——挡在写入口更合适。
    """
    raw = raw if isinstance(raw, dict) else {}
    strength = _text(raw.get('strength'), 16).lower()
    if strength not in VISUAL_STRENGTHS:
        strength = DEFAULT_STRENGTH
    return {
        'image_prompt': _text(raw.get('image_prompt'), MAX_PROMPT),
        'negative': _text(raw.get('negative'), MAX_NEGATIVE),
        'loras': _clean_loras(raw.get('loras')),
        'strength': strength,
    }


def has_visual(visual):
    """只填了强度不算有形象，必须至少有一项实际内容。"""
    visual = normalize_visual(visual)
    return bool(visual['image_prompt'] or visual['negative'] or visual['loras'])


def is_active(visual):
    visual = normalize_visual(visual)
    return visual['strength'] != 'off' and has_visual(visual)


def wants_character(text, name=''):
    """这一轮是不是在要「这个角色」本身。

    中文提示词里角色名一般原样出现（「画砚秋站在桥上」），英文提示词不会带
    中文名，所以再用一组强信号词兜底；两者都不中就当普通画面处理。
    """
    text = str(text or '')
    if not text.strip():
        return False
    name = str(name or '').strip()
    if name and name in text:
        return True
    lowered = text.casefold()
    return any(cue.casefold() in lowered for cue in CHARACTER_CUES)


def context_lines(visual, requested=False):
    """给对话模型的形象段落。**默认不给**，只有点名要这个角色时才注入。

    soft 靠这一段让模型自己把角色写进提示词；strict 也带上，
    因为模型知道长相后写的动作、服装才不会跑偏。
    以前不分场合一律注入，结果「画个山谷」也会冒出一个银发少女。
    """
    if not requested:
        return []
    visual = normalize_visual(visual)
    if not is_active(visual):
        return []
    lines = ['角色形象（出图时按此保持一致）：']
    if visual['image_prompt']:
        lines.append('外观：' + visual['image_prompt'])
    if visual['negative']:
        lines.append('不要出现：' + visual['negative'])
    if visual['loras']:
        lines.append('已装配的 LoRA：' + '、'.join(
            f"{item['name']}（{item['strength']}）" for item in visual['loras']))
    if visual['strength'] == 'strict':
        lines.append('用户要求画这个角色时，必须沿用以上外观；外观冲突以外的一般描述由用户决定。')
    return lines


def _split_tags(text):
    """按中英文逗号切负面词，去重保序，顺带吃掉多余空格。"""
    seen, tags = set(), []
    for tag in str(text or '').replace('，', ',').split(','):
        tag = tag.strip()
        key = tag.casefold()
        if tag and key not in seen:
            seen.add(key)
            tags.append(tag)
    return tags


def compose_system(sections, protocol, fallback):
    """角色会话的系统提示：人设段落 + 出图协议。

    这两段来源不同（角色库 / 前端页面），任何一方都不该把另一方顶掉：
    早前角色会话直接替换 system_prompt，模型就不知道要输出 IMAGE，出图链路断掉。
    """
    body = '\n\n'.join([part for part in (sections or []) if part]) or fallback
    protocol = str(protocol or '').strip()
    return f'{body}\n\n{protocol}' if protocol else body


def compose(prompt, negative, loras, visual, requested=False):
    """把角色视觉合进一次生成请求。

    只在 strict 且本轮点名要这个角色时动参数：soft 依赖 context_lines() 交给模型发挥。
    返回 applied 标签供界面显示「本次应用了什么」，不改变调用方原有结构。
    """
    visual = normalize_visual(visual)
    prompt = str(prompt or '')
    negative = str(negative or '')
    loras = [item for item in (loras or []) if isinstance(item, dict) and item.get('name')]
    if not requested or not is_active(visual):
        return {'prompt': prompt, 'negative': negative, 'loras': loras, 'applied': []}
    if visual['strength'] != 'strict':
        return {'prompt': prompt, 'negative': negative, 'loras': loras, 'applied': []}

    applied = []
    prefix = visual['image_prompt']
    if prefix and prefix.casefold() not in prompt.casefold():
        prompt = f'{prefix}, {prompt}' if prompt.strip() else prefix
        applied.append('形象锚定')

    if visual['negative']:
        merged = _split_tags(negative)
        existing = {tag.casefold() for tag in merged}
        extra = [tag for tag in _split_tags(visual['negative']) if tag.casefold() not in existing]
        if extra:
            negative = ', '.join(merged + extra)
            applied.append('负面词')

    if visual['loras']:
        by_name = {str(item['name']).casefold(): dict(item) for item in loras}
        for item in visual['loras']:
            by_name[item['name'].casefold()] = dict(item)
        loras = list(by_name.values())
        applied.append(f"LoRA ×{len(visual['loras'])}")

    return {'prompt': prompt, 'negative': negative, 'loras': loras, 'applied': applied}
