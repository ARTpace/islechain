"""对话里的结构化追问（ask_user）：工具调用挂起，等用户填表后把答案交回模型。

和审批的区别：审批只回「准 / 不准」，这里要回多个字段。挂起用 asyncio.Future，
由 ``POST /api/chat/ask/{form_id}`` 唤醒；超时或流被取消就当作用户没回答。
"""

from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field

FIELD_TYPES = ('text', 'textarea', 'select', 'multi', 'confirm')
MAX_FIELDS = 6
MAX_OPTIONS = 12
MAX_TITLE = 120
MAX_LABEL = 80
MAX_ANSWER = 800
MAX_NOTE = 300
DEFAULT_TIMEOUT = 600.0
WAIT_TIMEOUT_MS = 660_000

_KEY_RE = re.compile(r'^[A-Za-z0-9_-]{1,32}$')

ASK_SPEC = {
    'type': 'function',
    'function': {
        'name': 'ask_user',
        'description': (
            '一次性问清多项信息时用这个表单（最多 6 个字段），用户会在对话里看到一张卡并填写。'
            '适合：风格/尺寸/数量等参数、二选一以上的选项、要用户逐项确认的清单。'
            '不适合：一句话就能问清的确认，或你自己能从上下文推断的信息——那些直接问或直接做。'
            '用户提交后会拿到答案；用户没填或超时会返回 answered=false，此时改用一句话追问，不要重复弹表。'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'title': {'type': 'string', 'maxLength': MAX_TITLE, 'description': '表单标题，一句话说明在问什么'},
                'note': {'type': 'string', 'maxLength': MAX_NOTE, 'description': '可选的补充说明'},
                'fields': {
                    'type': 'array',
                    'minItems': 1,
                    'maxItems': MAX_FIELDS,
                    'items': {
                        'type': 'object',
                        'properties': {
                            'key': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,32}$', 'description': '字段名，答案里用它做键'},
                            'label': {'type': 'string', 'maxLength': MAX_LABEL, 'description': '给用户看的字段名'},
                            'type': {'type': 'string', 'enum': list(FIELD_TYPES),
                                     'description': 'text=单行；textarea=多行；select=单选；multi=多选；confirm=是/否'},
                            'options': {'type': 'array', 'maxItems': MAX_OPTIONS,
                                        'items': {'type': 'string', 'maxLength': MAX_ANSWER},
                                        'description': 'select / multi 的候选值'},
                            'required': {'type': 'boolean', 'description': '是否必填，默认 true'},
                            'placeholder': {'type': 'string', 'maxLength': MAX_ANSWER, 'description': '输入提示'},
                        },
                        'required': ['key', 'label', 'type'],
                        'additionalProperties': False,
                    },
                },
            },
            'required': ['title', 'fields'],
            'additionalProperties': False,
        },
    },
}


def _text(value, limit):
    return str('' if value is None else value).strip()[:limit]


def _options(value):
    rows = []
    for item in value if isinstance(value, list) else []:
        text = _text(item, MAX_ANSWER)
        if text and text not in rows:
            rows.append(text)
        if len(rows) >= MAX_OPTIONS:
            break
    return rows


def normalize(payload) -> dict:
    """把模型给的参数整理成可直接渲染的表单；不合法直接 ValueError（由网关转成工具报错）。"""
    if not isinstance(payload, dict):
        raise ValueError('表单参数必须是对象')
    title = _text(payload.get('title'), MAX_TITLE)
    if not title:
        raise ValueError('表单需要标题')
    rows = payload.get('fields')
    if not isinstance(rows, list) or not rows:
        raise ValueError('表单至少需要一个字段')
    if len(rows) > MAX_FIELDS:
        raise ValueError(f'表单最多 {MAX_FIELDS} 个字段')
    fields, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('字段必须是对象')
        key = _text(row.get('key'), 32)
        if not _KEY_RE.match(key):
            raise ValueError(f'字段名不合法：{key or "(空)"}')
        if key in seen:
            raise ValueError(f'字段名重复：{key}')
        seen.add(key)
        kind = _text(row.get('type'), 20)
        if kind not in FIELD_TYPES:
            raise ValueError(f'字段类型不支持：{kind or "(空)"}')
        label = _text(row.get('label'), MAX_LABEL) or key
        item = {'key': key, 'label': label, 'type': kind,
                'required': bool(row.get('required', True)) if 'required' in row else True}
        options = _options(row.get('options'))
        if kind in ('select', 'multi'):
            if not options:
                raise ValueError(f'字段 {key} 需要 options')
            item['options'] = options
        placeholder = _text(row.get('placeholder'), MAX_ANSWER)
        if placeholder:
            item['placeholder'] = placeholder
        fields.append(item)
    form = {'title': title, 'fields': fields}
    note = _text(payload.get('note'), MAX_NOTE)
    if note:
        form['note'] = note
    return form


def _coerce(form, answers) -> dict:
    """校验用户提交的答案：必填不能空、select / multi 只能从 options 里选。"""
    if not isinstance(answers, dict):
        raise ValueError('答案必须是对象')
    result = {}
    for item in form['fields']:
        key, kind = item['key'], item['type']
        raw = answers.get(key)
        if kind in ('select', 'confirm'):
            value = _text(raw, MAX_ANSWER)
            if kind == 'confirm' and value in ('是', '否'):
                pass
            elif kind == 'select' and value and value not in item.get('options', []):
                raise ValueError(f'字段 {key} 的取值不在选项里')
            if not value and item['required']:
                raise ValueError(f'字段 {item["label"]} 必填')
            result[key] = value
        elif kind == 'multi':
            values = [text for text in (_text(entry, MAX_ANSWER) for entry in (raw if isinstance(raw, list) else []))
                      if text in item.get('options', [])]
            if not values and item['required']:
                raise ValueError(f'字段 {item["label"]} 至少选一项')
            result[key] = values
        else:
            value = _text(raw, MAX_ANSWER)
            if not value and item['required']:
                raise ValueError(f'字段 {item["label"]} 必填')
            result[key] = value
    return result


@dataclass
class PendingAsk:
    id: str
    session: str
    form: dict
    future: asyncio.Future
    answered: bool = field(default=False)

    def public(self) -> dict:
        return {'id': self.id, 'session': self.session, **self.form}


_PENDING: dict[str, PendingAsk] = {}


def open_ask(session: str, payload) -> PendingAsk:
    form = normalize(payload)
    loop = asyncio.get_running_loop()
    pending = PendingAsk(id=uuid.uuid4().hex, session=str(session or ''),
                         form=form, future=loop.create_future())
    _PENDING[pending.id] = pending
    return pending


def get_ask(form_id: str) -> PendingAsk | None:
    return _PENDING.get(str(form_id or ''))


def resolve(form_id: str, answers) -> bool:
    """用户提交答案：唤醒挂起的工具调用。表单不存在或已结束时返回 False。"""
    pending = _PENDING.get(str(form_id or ''))
    if pending is None or pending.future.done():
        return False
    values = _coerce(pending.form, answers)
    pending.answered = True
    pending.future.set_result(values)
    _PENDING.pop(pending.id, None)
    return True


def close(form_id: str) -> None:
    """流被取消 / 超时：撤掉挂起，别把 Future 留在表里。"""
    pending = _PENDING.pop(str(form_id or ''), None)
    if pending is not None and not pending.future.done():
        pending.future.cancel()


def close_session(session: str) -> None:
    for form_id, pending in list(_PENDING.items()):
        if pending.session == str(session or ''):
            close(form_id)


async def wait_ask(pending: PendingAsk, timeout: float = DEFAULT_TIMEOUT) -> dict | None:
    """等用户填表；超时返回 None。外层被取消时继续往上抛，别把取消吞掉。"""
    try:
        return await asyncio.wait_for(pending.future, timeout=timeout)
    except asyncio.TimeoutError:
        close(pending.id)
        return None
    except asyncio.CancelledError:
        close(pending.id)
        task = asyncio.current_task()
        if task is not None and getattr(task, 'cancelling', lambda: 0)():
            raise
        return None
