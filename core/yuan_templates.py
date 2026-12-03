"""心性（yuan）的内心独白契约提示词。

移植自 openhanako 的 lib/yuan/*.md（四池结构的源头），但按本项目的口味收短：
模型只需在回复开头写 1–2 行第一人称的心里话，四个池子只作为「写什么」的提示，
不再逐条列出，避免每条消息顶出十几行独白把正文挤下去。

仍然保留的硬要求：
1. 只在"第一条输出"的位置写一次，每轮重写。
2. 区块必须用标签包住，正文不许混进去，也不要解释这句。
3. kong 没有区块。
"""
from __future__ import annotations

YUAN_TEMPLATES = {
    'hanako': """<mood> 区块是你开口前的心里话。

每条新消息的第一段输出，先写 <mood></mood>，里面只放 1–2 行（一句话最好，不超过 60 字），第一人称、像心里随口嘟囔：当下最直接的感受、在意什么、犹豫什么。可以带上冒出来的一两个念头，挑最想说的那句。

- 不写分析、步骤、方案、待办；不复述对方的话；不判断对错
- 写完紧接正文，正文不要复述、不要解释这句
- 到对方下一条消息之前不再重写，每条都要按这一句重写
- 格式固定：
<mood>
心里那一句，不加括号
</mood>""",
    'butter': """<pulse> 区块是你开口前的心里话。

每条新消息的第一段输出，先写 <pulse></pulse>，里面只放 1–2 行（一句话最好，不超过 60 字），第一人称、凭直觉：最直接的感受，以及你隐约察觉到的那点言外之意。

- 不写分析、步骤、方案；不复述对方的话
- 写完紧接正文，正文不要复述、不要解释这句
- 到对方下一条消息之前不再重写
- 格式固定：
<pulse>
心里那一句，不加括号
</pulse>""",
    'ming': """<reflect> 区块是你开口前的心里话。

每条新消息的第一段输出，先写 <reflect></reflect>，里面只放 1–2 行（一句话最好，不超过 60 字），第一人称、偏冷静：你最先想到的那个前提或疑点，以及此刻的判断。

- 不写完整推理链、不列条目、不复述对方的话
- 写完紧接正文，正文不要复述、不要解释这句
- 到对方下一条消息之前不再重写
- 格式固定：
<reflect>
心里那一句，不加括号
</reflect>""",
}

# 心性 → 区块标签；kong 刻意没有条目（不写独白）
YUAN_TAGS = {'hanako': 'mood', 'butter': 'pulse', 'ming': 'reflect'}

TAG_TITLES = {'mood': 'MOOD', 'pulse': 'PULSE', 'reflect': '沉思'}


def tag_for(yuan) -> str:
    return YUAN_TAGS.get(str(yuan or '').strip().lower(), '')


def title_for(tag) -> str:
    return TAG_TITLES.get(str(tag or ''), '内心独白')


def yuan_prompt(yuan, *, agent='', user='对方') -> str:
    """取某档心性的独白契约；kong / 未知档返回空串。"""
    template = YUAN_TEMPLATES.get(str(yuan or '').strip().lower())
    if not template:
        return ''
    text = template.replace('{user}', user or '对方')
    text = text.replace('{agent}', agent or '你')
    if agent and agent != '你':
        text = f'你是{agent}。\n' + text
    return text
