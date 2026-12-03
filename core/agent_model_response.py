"""Read bounded model responses for the shared agent loop."""

import json
import re

from core.mcp_tools import MCPError


MODEL_RESPONSE_TOO_LARGE = '模型响应超过 2 MiB'


async def model_channel_error(response, headers):
    hints = {400: '模型渠道拒绝请求，请检查模型、上下文长度和工具参数格式',
             401: '模型渠道认证失败，请检查 API Key', 403: '模型渠道拒绝访问，请检查权限',
             429: '模型渠道限流或额度不足，请稍后重试或检查渠道余额'}
    detail = ''
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        raw.extend(chunk)
        if len(raw) > 16384:
            break
    try:
        body = json.loads(raw)
        error = body.get('error', {})
        detail = error.get('message', '') if isinstance(error, dict) else ''
        if not isinstance(detail, str):
            detail = ''
    except (ValueError, AttributeError):
        pass
    for value in headers.values():
        if isinstance(value, str) and value:
            detail = detail.replace(value, '[已隐藏]')
            if value.lower().startswith('bearer '):
                detail = detail.replace(value[7:], '[已隐藏]')
    detail = re.sub(r'(?:sk-|ghp_)[A-Za-z0-9_-]{8,}', '[已隐藏]', detail)
    hint = hints.get(response.status_code, '模型渠道暂时不可用，请检查渠道状态')
    return MCPError(f'{hint}（HTTP {response.status_code}）' + (f'：{detail[:500]}' if detail else ''))


async def read_stream_envelope(response, on_text):
    """把 OpenAI 流式响应累积成普通 envelope，正文增量实时交给 on_text。

    工具调用按 index 增量拼接 name/arguments，最终结构与一次性响应保持一致。
    """
    parts, calls, finish, usage, size = [], {}, None, None, 0
    async for line in response.aiter_lines():
        size += len(line)
        if size > 2 * 1024 * 1024:
            raise MCPError(MODEL_RESPONSE_TOO_LARGE)
        line = line.strip()
        if not line or line.startswith(':'):
            continue
        if line.startswith('data:'):
            line = line[5:].strip()
        if not line:
            continue
        if line == '[DONE]':
            break
        try:
            chunk = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(chunk, dict):
            continue
        if chunk.get('usage'):
            usage = chunk['usage']
        for choice in chunk.get('choices') or []:
            if choice.get('finish_reason'):
                finish = choice['finish_reason']
            delta = choice.get('delta') or {}
            text = delta.get('content')
            if text:
                parts.append(text)
                await on_text(text)
            for call in delta.get('tool_calls') or []:
                slot = calls.setdefault(call.get('index', 0), {
                    'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                if call.get('id'):
                    slot['id'] = call['id']
                function = call.get('function') or {}
                if function.get('name'):
                    slot['function']['name'] += function['name']
                if function.get('arguments'):
                    slot['function']['arguments'] += function['arguments']
    message = {'role': 'assistant', 'content': ''.join(parts)}
    if calls:
        ordered = []
        for index in sorted(calls):
            slot = calls[index]
            if not slot['id']:
                slot['id'] = f'call_{index}'
            ordered.append(slot)
        message['tool_calls'] = ordered
    return {'choices': [{'message': message, 'finish_reason': finish}], 'usage': usage or {}}


async def read_model_envelope(response):
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        raw.extend(chunk)
        if len(raw) > 2 * 1024 * 1024:
            raise MCPError(MODEL_RESPONSE_TOO_LARGE)
    return json.loads(raw)
