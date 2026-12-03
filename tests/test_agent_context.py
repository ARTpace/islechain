import asyncio
from contextlib import asynccontextmanager
import json

import httpx
import pytest

from core.agent_context import compact_tool_history, remove_inline_history_images, todo_result
from core.agent_usage import UsageContext, usage_summary


def test_todo_replaces_list_and_rejects_invalid_status():
    items = [{'text': '核对资料', 'status': 'completed'}]
    assert todo_result({'todos': items}) == {'todos': items}
    with pytest.raises(ValueError):
        todo_result({'todos': [{'text': '核对资料', 'status': 'skipped'}]})


@pytest.mark.parametrize('granted', (True, False))
def test_canvas_memory_pin_uses_tool_approval(monkeypatch, granted):
    from core import agent_runtime as canvas_agent
    from core.agent_contracts import PolicyContext

    requests, approvals, changes = [], [], []

    def reply(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            assert 'pin_memory' in {tool['function']['name'] for tool in payload['tools']}
            message = {'role': 'assistant', 'tool_calls': [{'id': 'pin', 'type': 'function',
                'function': {'name': 'pin_memory', 'arguments': '{"text":"Keep this preference"}'}}]}
        else:
            message = {'role': 'assistant', 'content': 'Done'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    async def approve(details):
        approvals.append(details['tool'])
        return {'granted': granted}

    def save(text, pinned):
        changes.append((text, pinned))
        return {'pinned': pinned}

    client = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient',
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    result = asyncio.run(canvas_agent.run_model(
        'http://provider.test/v1', {}, 'test-model', [], [], approve=approve,
        policy_context=PolicyContext(owner='alice', entry='test'), persona_state={'memory_pin': save},
    ))
    assert approvals == ['pin_memory']
    assert changes == ([('Keep this preference', True)] if granted else [])
    assert result['trace'][-1]['status'] == ('completed' if granted else 'denied')


def test_approval_history_drops_inline_images_and_keeps_remote_references():
    reference = {'type': 'image_url', 'image_url': {'url': 'https://example.test/reference.png'}}
    text = {'type': 'text', 'text': 'Review this reference'}
    inline_image = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAAB'}}
    messages = [{'role': 'user', 'content': [text, inline_image, reference]}]

    trimmed, removed = remove_inline_history_images(messages)

    assert removed == 1
    assert trimmed[0]['content'] == [text, reference]
    assert messages[0]['content'] == [text, inline_image, reference]


def test_compaction_shrinks_old_results_and_preserves_pending_batch():
    messages = [{'role': 'user', 'content': 'Prepare the report'}]
    for index in range(5):
        call_id = f'call-{index}'
        messages.append({'role': 'assistant', 'tool_calls': [{'id': call_id}]})
        if index != 4:
            messages.append({'role': 'tool', 'tool_call_id': call_id, 'content': 'result ' * 6000})
    compacted, count = compact_tool_history(messages)

    assert count == 2
    assert compacted[0] == messages[0]
    assert compacted[5:] == messages[5:]
    for position in (2, 4):
        assert compacted[position]['tool_call_id'] == messages[position]['tool_call_id']
        assert len(compacted[position]['content']) < 2048
        assert 'SHA-256' in compacted[position]['content']
    assert compact_tool_history(compacted) == (compacted, 0)


def test_canvas_tool_loop_compacts_oversized_request_before_sending(monkeypatch):
    from core import agent_runtime as canvas_agent

    history = [{'role': 'user', 'content': 'Prepare the report'}]
    for index in range(8):
        call_id = f'call-{index}'
        history.extend([
            {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': call_id, 'type': 'function', 'function': {'name': 'canvas_read', 'arguments': '{}'},
            }]},
            {'role': 'tool', 'tool_call_id': call_id, 'content': 'a' * 65000},
        ])
    events = []

    async def receive(event):
        events.append(event)

    def reply(request):
        payload = json.loads(request.content)
        if payload['messages'][0]['role'] == 'system':
            return httpx.Response(503)
        assert len(request.content) < canvas_agent.MAX_TOOL_CONTEXT_BYTES
        for index, call in enumerate(payload['messages'][1::2]):
            assert call['tool_calls'][0]['id'] == payload['messages'][2 + 2 * index]['tool_call_id']
        assert payload['messages'][-1]['content'] == history[-1]['content']
        return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'content': 'Ready'}}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient',
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    result = asyncio.run(canvas_agent.run_model(
        'http://provider.test/v1', {}, 'test-model', history, [], emit=receive,
    ))
    assert result['text'] == 'Ready'
    assert [(event['level'], event['shortened_results']) for event in events
            if event['type'] == 'compact'] == [('local', 5)]


def test_model_compaction_preserves_user_and_latest_batches_and_records_usage(tmp_path, monkeypatch):
    from core import agent_runtime as canvas_agent

    user = {'role': 'user', 'content': 'Write the requested report'}
    system = {'role': 'system', 'content': 'Protect all credentials'}
    history = [system, user]
    for index in range(9):
        call_id = str(index)
        history.extend([
            {'role': 'assistant', 'tool_calls': [{'id': call_id, 'type': 'function',
                    'function': {'name': 'canvas_read', 'arguments': '{"key":"sensitive argument"}'}}]},
            {'role': 'tool', 'tool_call_id': call_id, 'content': 'a' * 62000},
        ])
    retained = history[-6:]
    requests = []
    events = []

    async def emit(event):
        events.append(event)

    def reply(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            material = payload['messages'][1]['content']
            assert len(material) < 24_010
            assert 'sensitive argument' not in material
            message = {'role': 'assistant', 'content': '旧报告已完成初稿。'}
        else:
            assert payload['messages'][:2] == [system, user]
            assert payload['messages'][-6:] == retained
            assert len(payload['messages']) < len(history)
            assert '仅供参考' in payload['messages'][2]['content']
            message = {'role': 'assistant', 'content': 'Ready'}
        return httpx.Response(200, json={'choices': [{'message': message}], 'usage': {'total_tokens': 7}})

    client = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient',
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    context = UsageContext(tmp_path, 'owner', 'canvas', 'run')
    result = asyncio.run(canvas_agent.run_model(
        'http://provider.test/v1', {}, 'test-model', history, [], emit=emit, usage_context=context,
    ))
    assert result['text'] == 'Ready'
    assert len(requests) == 2
    assert next(event for event in events if event['type'] == 'compact')['level'] == 'model'
    assert usage_summary(tmp_path, 'owner', tool='history_compact')['totals']['total_tokens'] == 7


def test_canvas_registered_inspection_validates_arguments_and_finishes_at_round_limit(monkeypatch):
    from core import agent_runtime as canvas_agent

    requests = []

    def reply(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 2:
            assert 'tools' not in payload
            assert payload['messages'][-2]['role'] == 'tool'
            assert 'secret_marker' not in payload['messages'][-2]['content']
        return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'tool_calls': [
            {'id': 'invalid', 'type': 'function', 'function': {'name': 'canvas_read', 'arguments': '{"extra":1}'}}
        ]}}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient',
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    snapshot = {'nodes': [{'id': 'secret_marker'}], 'connections': []}
    result = asyncio.run(canvas_agent.run_model('https://provider.test/v1', {}, 'test', [], [],
                                                snapshot=snapshot, max_rounds=1))
    assert len(requests) == 2
    assert result['trace'][0]['name'] == 'canvas_read'
    assert result['trace'][0]['status'] == 'denied'
    assert result['done'] is False


def test_readonly_role_rejects_forced_desk_write(monkeypatch):
    from core import agent_runtime

    model_requests = []
    writes = []

    def respond(request):
        payload = json.loads(request.content)
        model_requests.append(payload)
        names = {item['function']['name'] for item in payload['tools']}
        assert 'read_desk' in names and not names & {'write_desk', 'call_persona', 'command_member', 'assist_member'}
        if len(model_requests) == 1:
            message = {'role': 'assistant', 'tool_calls': [{'id': 'desk-write', 'type': 'function', 'function': {
                'name': 'write_desk', 'arguments': '{"text":"attempt"}'}}]}
        else:
            assert '只读工具' in payload['messages'][-1]['content']
            message = {'role': 'assistant', 'content': 'Finished'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(respond), **options))
    state = {'desk': lambda: {'text': 'note'}, 'desk_write': writes.append, 'captain': True}
    result = asyncio.run(agent_runtime.run_model('https://provider.test/v1', {}, 'model', [], [],
                                                 readonly_tools=True, persona_state=state))
    assert result['text'] == 'Finished' and not writes


def test_role_loads_requested_mcp_schema_on_the_next_turn(monkeypatch):
    from core import agent_runtime as canvas_agent

    @asynccontextmanager
    async def pool(*args, **kwargs):
        calls = {f'tool_{index:02d}': (None, f'tool_{index:02d}', 'fixture', 'readonly')
                 for index in range(30)}
        yield [{'type': 'function', 'function': {'name': name, 'parameters': {'type': 'object'}}}
               for name in calls], calls

    advertised = []

    def reply(request):
        payload = json.loads(request.content)
        advertised.append({tool['function']['name'] for tool in payload['tools'] if tool['function']['name'].startswith('tool_')})
        if len(advertised) == 1:
            message = {'role': 'assistant', 'tool_calls': [
                {'id': 'lookup', 'type': 'function', 'function': {
                    'name': 'search_tools', 'arguments': '{"query":"tool_29"}',
                }},
            ]}
        else:
            message = {'role': 'assistant', 'content': 'Ready'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent, 'tool_pool', pool)
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient',
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    result = asyncio.run(canvas_agent.run_model(
        'http://provider.test/v1', {}, 'test-model', [], ['fixture'],
        persona_state={'scope': ['fixture']},
    ))

    assert result['text'] == 'Ready'
    assert advertised == [set(), {'tool_29'}]


def test_long_tool_loop_keeps_batch_pairs_through_three_approval_checkpoints(monkeypatch):
    from core import agent_runtime as canvas_agent
    from core.agent_contracts import PolicyContext

    approvals = {11, 23, 35}
    dispatched = []
    calls_sent = 0
    compacted = []

    @asynccontextmanager
    async def pool(*args, **kwargs):
        tools = [{'type': 'function', 'function': {
            'name': name, 'parameters': {'type': 'object', 'additionalProperties': False},
        }} for name in ('read', 'write')]
        yield tools, {'read': (None, 'read', 'fixture', 'readonly'),
                      'write': (None, 'write', 'fixture', 'mutating')}

    async def invoke(_session, tool_name, _arguments, _display, _event):
        dispatched.append(tool_name)
        return 'x' * 20000, []

    async def emit(event):
        if event['type'] == 'compact':
            compacted.append(event['level'])

    def reply(request):
        nonlocal calls_sent
        payload = json.loads(request.content)
        if payload.get('max_tokens') == 600:
            return httpx.Response(200, json={'choices': [{'message': {'content': 'Earlier files checked.'}}]})
        assert len(request.content) <= canvas_agent.MAX_TOOL_CONTEXT_BYTES
        assert any(message.get('content') == 'Review the inputs' for message in payload['messages'])
        expected, received = [], []
        for message in payload['messages']:
            expected.extend(call['id'] for call in message.get('tool_calls', ()))
            if message['role'] == 'tool':
                received.append(message['tool_call_id'])
        assert expected == received
        if calls_sent == 40:
            message = {'role': 'assistant', 'content': 'Review complete'}
        else:
            calls_sent += 1
            name = 'write' if calls_sent in approvals else 'read'
            message = {'role': 'assistant', 'tool_calls': [{
                'id': str(calls_sent), 'type': 'function', 'function': {'name': name, 'arguments': '{}'},
            }]}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(canvas_agent, 'tool_pool', pool)
    monkeypatch.setattr(canvas_agent, '_call_tool', invoke)
    monkeypatch.setattr(canvas_agent.httpx, 'AsyncClient', lambda **kw:
                        original(transport=httpx.MockTransport(reply), **kw))

    async def run():
        checkpoint = None
        for call_number in sorted(approvals):
            result = await execute(checkpoint)
            pause = result['approval_pause']
            assert len(dispatched) == call_number - 1
            checkpoint = json.loads(json.dumps(pause['checkpoint']))
            checkpoint['decision'] = {'allow': True, 'fingerprint': pause['fingerprint']}
        return await execute(checkpoint)

    async def execute(checkpoint):
        return await canvas_agent.run_model('http://provider.test/v1', {}, 'test-model',
            [{'role': 'user', 'content': 'Review the inputs'}], ['fixture'],
            policy_context=PolicyContext(owner='alice', entry='test', server_ids=frozenset({'fixture'})),
            emit=emit, max_rounds=48, suspend_for_approval=True, checkpoint=checkpoint)

    assert asyncio.run(run())['text'] == 'Review complete'
    assert len(dispatched) == 40
    assert dispatched.count('write') == 3
    assert 'model' in compacted
