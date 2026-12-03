"""上下文预算：按 token 算历史、决定什么时候压缩。

对齐 openhanako 的做法（`lib/llm/estimate-text-tokens.ts` + `core/compaction-utils.ts`）：
只做保守估算（宁可高估），按模型窗口留出输出与工具余量，超出就把较早的部分交给摘要。
"""
from __future__ import annotations

import os
import re

# 每个中文字大约 1 token，英文按 4 字符 1 token；图片按 data URL 长度折算，另给固定底价。
CJK_RE = re.compile(r'[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]')
IMAGE_BASE_TOKENS = 850
MESSAGE_OVERHEAD = 6
PART_OVERHEAD = 4

DEFAULT_WINDOW = int(os.getenv('CONTEXT_WINDOW_DEFAULT', '128000'))
OUTPUT_RESERVE = int(os.getenv('CONTEXT_OUTPUT_RESERVE', '8000'))
COMPACT_AT = float(os.getenv('CONTEXT_COMPACT_AT', '0.85'))
# 最近这段不压缩：留得比压缩阈值宽松一点，避免压完下一轮又立刻压
KEEP_RECENT_RATIO = float(os.getenv('CONTEXT_KEEP_RECENT_RATIO', '0.4'))
MIN_KEEP_MESSAGES = 6
MIN_COMPRESS_MESSAGES = 4
MIN_COMPRESS_TOKENS = 1200
SUMMARY_CHARS = 1800
BATCH_MESSAGES = 32
EXCERPT_COUNT = 8
EXCERPT_CHARS = 240

# 模型名里带这些关键字就按对应窗口算；命中不了用 DEFAULT_WINDOW。
WINDOWS = (
    ('gemini', 1000000),
    ('claude', 200000),
    ('gpt-4.1', 1000000),
    ('gpt-4o', 128000),
    ('gpt-5', 400000),
    ('o3', 200000),
    ('o4', 200000),
    ('deepseek', 128000),
    ('qwen', 131072),
    ('glm', 128000),
    ('kimi', 131072),
    ('moonshot', 131072),
    ('doubao', 128000),
    ('hunyuan', 32000),
    ('ernie', 128000),
)


def estimate_text_tokens(text) -> int:
    """保守估：中文 1 字 1 token，其余 4 字符 1 token。"""
    if not isinstance(text, str) or not text:
        return 0
    cjk = len(CJK_RE.findall(text))
    other = len(text) - cjk
    return cjk + (other + 3) // 4


def estimate_message_tokens(item) -> int:
    """一条会话记录（或上游 message）大约占多少 token。"""
    if not isinstance(item, dict):
        return 0
    total = MESSAGE_OVERHEAD
    content = item.get('content')
    if isinstance(content, str):
        total += estimate_text_tokens(content)
    elif isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            kind = part.get('type')
            if kind == 'text':
                total += PART_OVERHEAD + estimate_text_tokens(part.get('text'))
            elif kind == 'image_url':
                url = ((part.get('image_url') or {}) or {}).get('url') or ''
                # 图片本身按固定底价，加上 data URL 的 base64 体积折算，别让一张图看着像免费
                total += PART_OVERHEAD + IMAGE_BASE_TOKENS + estimate_text_tokens(str(url)[:4000])
    quote = item.get('quote')
    if isinstance(quote, dict):
        total += estimate_text_tokens(quote.get('text'))
    for doc in item.get('documents') or []:
        if isinstance(doc, dict):
            total += estimate_text_tokens(doc.get('name'))
    for ref in item.get('attachments') or []:
        if isinstance(ref, dict):
            total += IMAGE_BASE_TOKENS // 2
    return total


def estimate_messages_tokens(items) -> int:
    return sum(estimate_message_tokens(item) for item in (items or []))


def model_window(model: str = '') -> int:
    name = str(model or '').lower()
    for key, window in WINDOWS:
        if key in name:
            return window
    return DEFAULT_WINDOW


def budgets(window: int) -> dict:
    """一次请求能用多少：留给最近历史、压缩阈值、输出预留。"""
    window = max(8000, int(window or DEFAULT_WINDOW))
    reserve = min(OUTPUT_RESERVE, max(1024, window // 8))
    usable = max(2048, window - reserve)
    return {
        'window': window,
        'reserve': reserve,
        'usable': usable,
        'compact_at': int(usable * COMPACT_AT),
        'keep_recent': int(usable * KEEP_RECENT_RATIO),
    }


def plan_history(messages, *, model: str = '', window: int = 0, pair_aligned: bool = False) -> dict:
    """把整段历史切成「最近保留」和「交给摘要」。

    从最新一条往回累加，超出 `keep_recent` 的部分进 older；pair_aligned 时按 user+assistant
    成对切，避免把半轮丢给摘要、另半轮留在上下文里。
    """
    items = [item for item in (messages or []) if isinstance(item, dict)]
    plan = budgets(window or model_window(model))
    keep_recent = plan['keep_recent']
    if pair_aligned:
        completed = []
        for user, assistant in zip(items, items[1:]):
            if user.get('role') == 'user' and assistant.get('role') == 'assistant':
                completed.extend((user, assistant))
        tail = items[len(completed):]          # 末尾那条本轮提问（或不完整的半轮）
        cursor = len(completed)
        used = estimate_messages_tokens(tail)
        while cursor >= 2:
            cost = estimate_messages_tokens(completed[cursor - 2:cursor])
            if used + cost > keep_recent:
                break
            used += cost
            cursor -= 2
        return {'recent': completed[cursor:] + tail, 'older': completed[:cursor],
                'tokens': used, 'older_tokens': estimate_messages_tokens(completed[:cursor]),
                **plan}
    cursor = len(items)
    used = 0
    while cursor > 0:
        cost = estimate_message_tokens(items[cursor - 1])
        if used + cost > keep_recent and cursor < len(items):
            break
        # 最后一条（本轮提问）永远保留，哪怕它自己就超预算
        used += cost
        cursor -= 1
    return {'recent': items[cursor:], 'older': items[:cursor],
            'tokens': used, 'older_tokens': estimate_messages_tokens(items[:cursor]), **plan}


def needs_compaction(older, *, tokens: int = 0) -> bool:
    """要不要为 older 跑一次摘要：条数与 token 双门槛，避免每轮都压一遍。"""
    items = [item for item in (older or []) if isinstance(item, dict)]
    if len(items) < MIN_COMPRESS_MESSAGES:
        return False
    return tokens >= MIN_COMPRESS_TOKENS or len(items) >= MIN_COMPRESS_MESSAGES * 2


def digest_messages(messages) -> str:
    """浓缩范围指纹：用来判断已有摘要还对不对得上这批消息。"""
    import hashlib
    import json as _json

    return hashlib.sha256(_json.dumps([item for item in (messages or [])], sort_keys=True)
                          .encode()).hexdigest()


def build_summary_material(messages, *, batches: int = 8) -> str:
    """把要压缩的消息摊成给模型看的材料：每条只取前 350 字，避免压缩请求本身超限。"""
    lines = []
    for item in (messages or [])[:BATCH_MESSAGES * batches]:
        role = '用户' if item.get('role') == 'user' else '助手'
        text = str(item.get('content') or '').strip()
        if not text:
            continue
        docs = item.get('documents') or []
        if docs:
            names = '、'.join(str(doc.get('name') or '') for doc in docs if isinstance(doc, dict))
            if names:
                text = '（附件：%s）%s' % (names, text)
        lines.append('%s：%s' % (role, text[:350]))
    return '\n'.join(lines)


def context_stats(messages, *, model: str = '', summary_extra: int = 0) -> dict:
    """给上下文环看的数字：已用 token、窗口、百分比、压缩过多少条。"""
    plan = budgets(model_window(model))
    role_messages = [item for item in (messages or []) if isinstance(item, dict)]
    tokens = estimate_messages_tokens(role_messages) + max(0, int(summary_extra or 0))
    percent = min(100, round(tokens * 100 / max(1, plan['usable'])))
    turns = sum(1 for item in role_messages if item.get('role') == 'assistant')
    return {'tokens': tokens, 'window': plan['window'], 'usable': plan['usable'],
            'percent': percent, 'messages': len(role_messages), 'turns': turns,
            'compact_at': plan['compact_at'], 'keep_recent': plan['keep_recent']}


def message_media_tokens(item) -> int:
    """一条消息里「附件与图片」那一摞的 token（正文另算进 text）。"""
    if not isinstance(item, dict):
        return 0
    total = 0
    for part in item.get('content') if isinstance(item.get('content'), list) else []:
        if isinstance(part, dict) and part.get('type') == 'image_url':
            url = ((part.get('image_url') or {}) or {}).get('url') or ''
            total += IMAGE_BASE_TOKENS + estimate_text_tokens(str(url)[:4000])
    for doc in item.get('documents') or []:
        if isinstance(doc, dict):
            total += estimate_text_tokens(doc.get('text') or doc.get('content') or '')
    for ref in item.get('attachments') or item.get('refs') or []:
        if isinstance(ref, dict) or isinstance(ref, str):
            total += IMAGE_BASE_TOKENS
    for url in item.get('image_urls') or []:
        if url:
            total += IMAGE_BASE_TOKENS
    return total


def breakdown(messages, *, system_chars: int = 0, summary_tokens: int = 0) -> list:
    """把「已发送的上下文」拆成几摞，供上下文面板画条形图。

    对齐 billion-context 的 `/acp` 口径：系统提示 / 摘要 / 附件与图片 / 对话文本。
    """
    text_tokens = media_tokens = 0
    for item in (messages or []):
        if not isinstance(item, dict):
            continue
        media_tokens += message_media_tokens(item)
        content = item.get('content')
        if isinstance(content, str):
            text_tokens += estimate_text_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get('type') == 'text':
                    text_tokens += estimate_text_tokens(part.get('text'))
    system_tokens = int(max(0, int(system_chars or 0)) * 0.75)
    rows = [('system', '系统提示', system_tokens),
            ('summary', '摘要', max(0, int(summary_tokens or 0))),
            ('media', '附件与图片', media_tokens),
            ('text', '对话文本', text_tokens)]
    total = sum(value for _, _, value in rows) or 1
    return [{'key': key, 'label': label, 'tokens': value,
             'percent': round(value * 100 / total, 1)} for key, label, value in rows]


def summary_blocks(summary) -> list:
    """摘要块账本：老会话只有一条 summary，这里补一个隐式块，形状统一。"""
    if not isinstance(summary, dict):
        return []
    blocks = [dict(item) for item in (summary.get('blocks') or []) if isinstance(item, dict)]
    if blocks:
        for index, block in enumerate(blocks):
            block.setdefault('id', 'b%d' % (index + 1))
            block.setdefault('active', True)
        return blocks
    if int(summary.get('count') or 0) > 0:
        return [{'id': 'b1', 'start': 0, 'end': int(summary.get('count') or 0),
                 'tokens': 0, 'chars': len(str(summary.get('text') or '')),
                 'topic': '', 'at': summary.get('at') or 0, 'active': True,
                 'legacy': True}]
    return []


def append_block(summary, *, start: int, end: int, tokens: int, text: str, digest: str,
                 at: int, topic: str = '') -> dict:
    """把这次压缩记成一个块，块里存下「折完之后的摘要快照」，方便撤回到上一块。"""
    blocks = [item for item in (summary.get('blocks') or []) if isinstance(item, dict)]
    blocks.append({'id': 'b%d' % (len(blocks) + 1), 'start': int(start), 'end': int(end),
                   'tokens': int(max(0, tokens)), 'chars': len(str(text or '')),
                   'topic': str(topic or '')[:60], 'at': int(at), 'active': True,
                   'snapshot': str(text or ''), 'digest': digest})
    return {'blocks': blocks, 'text': str(text or ''), 'count': int(end), 'digest': digest, 'at': int(at)}


def drop_last_block(summary) -> dict:
    """展开最近一块：摘要退回上一块的快照（没有就清空），下一轮这些原文会重新进上下文。"""
    blocks = [item for item in (summary.get('blocks') or []) if isinstance(item, dict)]
    if not blocks:
        return {}
    remaining = blocks[:-1]
    if not remaining:
        return {}
    last = remaining[-1]
    return {'blocks': remaining, 'text': str(last.get('snapshot') or ''),
            'count': int(last.get('end') or 0), 'digest': last.get('digest') or '',
            'at': int(last.get('at') or 0)}
