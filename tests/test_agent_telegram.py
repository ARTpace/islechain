import json
import sys

import httpx

from tools import agent_telegram


def test_text_chat_resumes_binding_after_interrupted_stream(tmp_path, monkeypatch):
    state_file = tmp_path / 'binding.json'
    chat_id = 22
    messages = []
    requests = []
    polls = iter([
        [{'update_id': 18, 'message': {'chat': {'id': 23, 'type': 'private'}, 'text': 'unauthorized'}},
         {'update_id': 19, 'message': {'chat': {'id': 22, 'type': 'group'}, 'text': 'group message'}},
         {'update_id': 20, 'message': {'chat': {'id': 22, 'type': 'private'}, 'text': 'first'}}],
        [{'update_id': 20, 'message': {'chat': {'id': 22, 'type': 'private'}, 'text': 'duplicate'}},
         {'update_id': 21, 'message': {'chat': {'id': 22, 'type': 'private'}, 'text': '/帮助'}},
         {'update_id': 22, 'message': {'chat': {'id': 22, 'type': 'private'}, 'text': 'continued'}}],
    ])

    def mock_http(request):
        if request.url.host == 'api.telegram.org':
            payload = json.loads(request.content)
            if request.url.path.endswith('/getUpdates'):
                updates = next(polls, None)
                if updates is None:
                    raise KeyboardInterrupt
                return httpx.Response(200, json={'ok': True, 'result': updates})
            messages.append(payload)
            return httpx.Response(200, json={'ok': True, 'result': {}})
        assert request.url.host == '127.0.0.1'
        assert request.headers['Authorization'] == 'Bearer fake-local-token'
        if request.url.path == '/api/providers':
            return httpx.Response(200, json={'providers': [
                {'id': 'local-provider', 'protocol': 'openai', 'chat_models': ['model-id']},
            ]})
        assert request.url.path == '/api/chat/stream'
        requests.append(json.loads(request.content))
        events = [{'type': 'meta', 'conversation': {'id': 'saved-conversation'}}]
        if len(requests) > 1:
            events.append({'type': 'done', 'conversation': {'id': 'saved-conversation'},
                           'message': {'content': 'continued response'}})
        return httpx.Response(200, text=''.join(f'data: {json.dumps(event)}\n\n' for event in events))

    client_type = httpx.Client
    monkeypatch.setattr(agent_telegram.httpx, 'Client',
                        lambda **kwargs: client_type(transport=httpx.MockTransport(mock_http), **kwargs))
    monkeypatch.setenv('ISLECHAIN_TELEGRAM_TOKEN', '100:fake-bot-token')
    monkeypatch.setenv('ISLECHAIN_TOKEN', 'fake-local-token')
    monkeypatch.setattr(sys, 'argv', ['agent_telegram.py', '-', str(chat_id), '--chat', '--state', str(state_file),
                                     '--provider', 'local-provider', '--model', 'model-id'])
    assert agent_telegram.main() == 1
    saved = json.loads(state_file.read_text(encoding='utf-8'))
    assert saved['conversation'] == 'saved-conversation' and saved['offset'] == 21
    assert saved['binding'] == [chat_id, '-', 7000, 'chat', '100', 'local-provider', 'model-id']
    assert 'fake-' not in state_file.read_text(encoding='utf-8')
    assert agent_telegram.main() == 0
    common = {'provider': 'local-provider', 'model': 'model-id', 'mode': 'chat', 'use_tools': False}
    assert requests == [dict(common, message='first', conversation_id=''),
                        dict(common, message='continued', conversation_id='saved-conversation')]
    assert messages == [
        {'chat_id': chat_id, 'text': text, 'link_preview_options': {'is_disabled': True}}
        for text in ['发送文字即可继续已绑定的对话。', 'continued response']
    ]


def test_party_status_uses_only_runs_received_in_bound_chat(tmp_path, monkeypatch):
    state_file = tmp_path / 'binding.json'
    chat_id = 22
    messages = []
    dispatched = []
    statuses = []
    updates = [
        {'update_id': update_id, 'message': {'chat': {'id': sender, 'type': chat_type}, 'text': text}}
        for update_id, sender, chat_type, text in [
            (1, chat_id, 'private', '/状态'),
            (2, chat_id, 'private', '/帮助'),
            (3, chat_id, 'private', 'first task'),
            (3, chat_id, 'private', 'duplicate task'),
            (4, chat_id, 'private', '/派工 second task'),
            (5, 23, 'private', '/状态'),
            (6, chat_id, 'group', '/状态 run-2'),
            (7, chat_id, 'private', '/状态 stranger-run'),
            (8, chat_id, 'private', '/状态'),
            (9, chat_id, 'private', '/状态 run-1'),
        ]
    ]
    polls = iter([updates])

    def mock_http(request):
        if request.url.host == 'api.telegram.org':
            if request.url.path.endswith('/getUpdates'):
                batch = next(polls, None)
                if batch is None:
                    raise KeyboardInterrupt
                return httpx.Response(200, json={'ok': True, 'result': batch})
            assert request.url.path.endswith('/sendMessage')
            payload = json.loads(request.content)
            assert payload['chat_id'] == chat_id
            messages.append(payload['text'])
            return httpx.Response(200, json={'ok': True, 'result': {}})
        assert request.url.host == '127.0.0.1'
        assert request.headers['Authorization'] == 'Bearer fake-local-token'
        if request.method == 'POST':
            assert request.url.path == '/api/party/stream'
            dispatched.append(json.loads(request.content))
            event = {'type': 'meta', 'conversationId': 'team-chat', 'runId': f'run-{len(dispatched)}'}
            return httpx.Response(200, text=f'data: {json.dumps(event)}\n\n')
        assert request.method == 'GET'
        statuses.append(request.url.path)
        return httpx.Response(200, json={
            'status': 'running', 'steps': [{'status': 'done'}, {'status': 'running'}], 'summary': '进度摘要',
        })

    client_type = httpx.Client
    monkeypatch.setattr(agent_telegram.httpx, 'Client',
                        lambda **kwargs: client_type(transport=httpx.MockTransport(mock_http), **kwargs))
    monkeypatch.setenv('ISLECHAIN_TELEGRAM_TOKEN', '100:fake-bot-token')
    monkeypatch.setenv('ISLECHAIN_TOKEN', 'fake-local-token')
    monkeypatch.setattr(sys, 'argv', ['agent_telegram.py', 'team', str(chat_id), '--party-chat',
                                     '--state', str(state_file)])

    assert agent_telegram.main() == 0
    assert [row['message'] for row in dispatched] == ['first task', 'second task']
    assert [row['request_id'] for row in dispatched] == ['telegram-22-3', 'telegram-22-4']
    assert dispatched[1]['conversation_id'] == 'team-chat'
    assert statuses == ['/api/party/run/run-2', '/api/party/run/run-1']
    assert messages == [
        '这个私聊还没有已接收的小队任务。',
        '发送任务说明即可派工。\n/状态 查看最近任务\n/状态 任务编号 查看指定任务',
        '任务已接收。发送 /状态 查看进度。\n任务编号 run-1',
        '任务已接收。发送 /状态 查看进度。\n任务编号 run-2',
        '请输入本聊天收到的任务编号。',
        'run-2\n状态 running\n已完成 1/2 步\n进度摘要',
        'run-1\n状态 running\n已完成 1/2 步\n进度摘要',
    ]
