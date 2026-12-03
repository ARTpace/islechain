"""内心独白区块的解析与剥离。

模型被要求把「心里话」写成回复开头的 <mood> / <pulse> / <reflect> 区块。
这里负责把它从正文里切出来，且能处理流式输出的半截标签：

- 只在回复开头识别，正文中间的同名标签不动（避免误伤正常内容）。
- 开头允许有空白；只要不是本区块的开标签，就判定为没有独白。
- 网页中继渠道（WebGate 转元宝）会在正文前塞一小段英文标记（如 "Expand"），
  它属于渠道噪声、不是模型的话，识别到区块时连它一起丢掉；
  但中文前缀不动，避免把真正的开头正文吃掉。
- 流式过程中保留可能是闭合标签前缀的尾巴，避免 "…</mo" + "od>" 被切坏。
- 结尾没有闭合时，已写出的部分仍算独白，不丢字（openhanako 同款取舍）。
"""
from __future__ import annotations

import re

from core.yuan_templates import tag_for

MAX_LEAD = 64  # 开头允许多少字符的空白/垃圾，用来判断"这不是独白"


def _relay_noise(text: str) -> bool:
    """中继渠道塞在区块前的小标记：全是 ASCII、不含换行、长度不超过 MAX_LEAD。

    元宝这类网页端转出来的文本常带 "Expand" / "Expanded" 之类的界面词，
    它们既不是模型的话，也不该出现在气泡里；只要后面紧跟独白区块就当噪声丢掉。
    """
    if len(text) > MAX_LEAD:
        return False
    return all(ch != '\n' and ord(ch) < 128 for ch in text)


class InnerVoiceStream:
    """把模型正文流切成 ('inner', 心里话) / ('content', 正文) 两路。"""

    def __init__(self, tag: str = ''):
        self.tag = (tag or '').strip().lower()
        self.phase = 'lead' if self.tag else 'body'
        self._buf = ''
        self._open = f'<{self.tag}>' if self.tag else ''
        self._close = f'</{self.tag}>' if self.tag else ''

    # ---- 内部 ----
    def _feed_lead(self, text, out):
        self._buf += text
        low = self._buf.lower()
        pos = low.find(self._open)
        if pos >= 0:
            head = self._buf[:pos]
            # 空白的、或中继塞的英文小标记，都算噪声，连同区块一起丢掉
            if not head.strip() or _relay_noise(head):
                idx = pos + len(self._open)
                self.phase = 'inner'
                rest = self._buf[idx:]
                self._buf = ''
                self._feed_inner(rest, out)
                return
            # 标签前面已经是正文：判定没有独白，原样放行
            self.phase = 'body'
            out.append(('content', self._buf))
            self._buf = ''
            return
        # 还没见到开标签：空白 / 半个标签 / 短英文噪声都先攒着，等下一个 chunk 再判
        probe = low.lstrip()
        if _relay_noise(self._buf) or self._open.startswith(probe):
            return
        self.phase = 'body'
        out.append(('content', self._buf))
        self._buf = ''

    def _feed_inner(self, text, out):
        self._buf += text
        low = self._buf.lower()
        pos = low.find(self._close)
        if pos >= 0:
            inner = self._buf[:pos]
            rest = self._buf[pos + len(self._close):]
            self._buf = ''
            if inner:
                out.append(('inner', inner))
            self.phase = 'body'
            if rest:
                self._feed_body(rest, out)
            return
        # 保住可能是闭合标签前缀的尾巴
        hold = 0
        for size in range(min(len(self._close) - 1, len(self._buf)), 0, -1):
            if self._close.startswith(self._buf[-size:].lower()):
                hold = size
                break
        if hold:
            emit = self._buf[:-hold]
            self._buf = self._buf[-hold:]
        else:
            emit = self._buf
            self._buf = ''
        if emit:
            out.append(('inner', emit))

    def _feed_body(self, text, out):
        if text:
            out.append(('content', text))

    # ---- 对外 ----
    def feed(self, text: str):
        out = []
        if not text:
            return out
        if not self.tag:
            return [('content', text)]
        if self.phase == 'lead':
            self._feed_lead(text, out)
        elif self.phase == 'inner':
            self._feed_inner(text, out)
        else:
            self._feed_body(text, out)
        return out

    def flush(self):
        out = []
        if not self.tag or not self._buf:
            return out
        if self.phase == 'inner':
            out.append(('inner', self._buf))
        else:
            out.append(('content', self._buf))
        self._buf = ''
        return out


def split_inner(text: str, yuan: str):
    """非流式场景：返回 (心里话, 正文, 标签)。"""
    tag = tag_for(yuan)
    if not tag:
        return '', text or '', ''
    parser = InnerVoiceStream(tag)
    inner, body = [], []
    for kind, chunk in parser.feed(text or '') + parser.flush():
        (inner if kind == 'inner' else body).append(chunk)
    return ''.join(inner).strip(), ''.join(body).strip(), tag


_PAIRED = re.compile(r'<(mood|pulse|reflect)>[\s\S]*?</\1>\s*', re.I)


def strip_inner_tags(text: str) -> str:
    """对外渠道/摘要用：把所有已闭合的独白区块整段去掉。"""
    if not text:
        return text
    return _PAIRED.sub('', text).strip()
