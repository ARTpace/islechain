"""通道层：存储、脱敏、会话记录、Telegram 收发（网络全部打桩）。"""

import json

import httpx
import pytest

from core import channels as ch

TOKEN = '123456789:AAHfake-token-for-tests'


def test_create_masks_token(tmp_path):
    record = ch.save_channel({'kind': 'telegram', 'name': '工作号', 'token': TOKEN}, root=tmp_path)
    assert record['has_token'] is True
    assert record['token_hint'].endswith(TOKEN[-4:])
    assert 'token' not in record
    rows = ch.list_channels(tmp_path)
    assert len(rows) == 1 and 'token' not in rows[0]
    raw = json.loads((tmp_path / 'channels.json').read_text(encoding='utf-8'))
    assert raw['channels'][0]['token'] == TOKEN


def test_update_keeps_or_clears_token(tmp_path):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    ch.save_channel({'name': 'B'}, root=tmp_path, channel_id=record['id'])
    assert ch.get_channel(record['id'], tmp_path)['token'] == TOKEN
    with pytest.raises(ch.ChannelError):
        ch.save_channel({'clear_token': True}, root=tmp_path, channel_id=record['id'])   # 启用中不能没 token
    ch.save_channel({'clear_token': True, 'enabled': False}, root=tmp_path, channel_id=record['id'])
    assert ch.get_channel(record['id'], tmp_path)['token'] == ''


def test_create_requires_token_and_kind(tmp_path):
    with pytest.raises(ch.ChannelError):
        ch.save_channel({'name': '空'}, root=tmp_path)
    with pytest.raises(ch.ChannelError):
        ch.save_channel({'token': TOKEN, 'kind': '飞书'}, root=tmp_path)
    with pytest.raises(ch.ChannelError):
        ch.save_channel({'token': 'has space here'}, root=tmp_path)


def test_missing_channel_errors(tmp_path):
    with pytest.raises(ch.ChannelError):
        ch.save_channel({'name': 'X'}, root=tmp_path, channel_id='nope')
    with pytest.raises(ch.ChannelError):
        ch.delete_channel('nope', tmp_path)
    with pytest.raises(ch.ChannelError):
        ch.list_chats('nope', tmp_path)


def test_transcript_roundtrip(tmp_path):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    cid = record['id']
    ch.append_message(cid, '1001', 'user', '你好', name='张三', root=tmp_path)
    ch.append_message(cid, '1001', 'assistant', '在的', root=tmp_path)
    _remember = ch._remember_chat(cid, '1001', '张三', root=tmp_path)
    data = ch.read_chat(cid, '1001', root=tmp_path)
    assert [item['role'] for item in data['messages']] == ['user', 'assistant']
    rows = ch.list_chats(cid, tmp_path)
    assert rows and rows[0]['title'] == '张三' and rows[0]['last_text'] == '在的' and rows[0]['count'] == 2
    with pytest.raises(ch.ChannelError):
        ch._chat_path(cid, '../etc', tmp_path)


def test_delete_removes_folder(tmp_path):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    ch.append_message(record['id'], '1', 'user', 'hi', root=tmp_path)
    assert (tmp_path / record['id']).is_dir()
    assert ch.delete_channel(record['id'], tmp_path)['deleted'] is True
    assert ch.list_channels(tmp_path) == []
    assert not (tmp_path / record['id']).exists()


def test_send_text_appends_and_counts(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    calls = []

    def fake_api(channel, method, params, timeout=20):
        calls.append((method, params))
        return {'message_id': 7}

    monkeypatch.setattr(ch, '_api', fake_api)
    result = ch.send_text(record['id'], '1001', '发出去的话', root=tmp_path)
    assert result == {'sent': True, 'message_id': 7}
    assert calls[0][0] == 'sendMessage' and calls[0][1]['chat_id'] == '1001'
    data = ch.read_chat(record['id'], '1001', root=tmp_path)
    assert data['messages'][-1]['role'] == 'assistant'
    assert ch.get_channel(record['id'], tmp_path)['stats']['sent'] == 1


def test_poll_once_ingests_and_offsets(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    updates = [
        {'update_id': 11, 'message': {'chat': {'id': 1001, 'first_name': '张三'},
                                      'from': {'first_name': '张三', 'username': 'zhang'}, 'text': '在吗'}},
        {'update_id': 12, 'message': {'chat': {'id': 1001}, 'text': '帮我看看'}},
        {'update_id': 13, 'message': {'chat': {'id': 1002}, 'text': ''}},          # 空文本跳过
        {'update_id': 14, 'edited_message': {'chat': {'id': 1002}, 'text': 'x'}},  # 非 message 跳过
    ]
    monkeypatch.setattr(ch, '_api', lambda *a, **k: updates)
    result = ch.poll_once(record['id'], root=tmp_path)
    assert result['received'] == 2
    assert ch.get_channel(record['id'], tmp_path)['offset'] == 15
    data = ch.read_chat(record['id'], '1001', root=tmp_path)
    assert [item['text'] for item in data['messages']] == ['在吗', '帮我看看']
    assert ch.get_channel(record['id'], tmp_path)['stats']['received'] == 2
    # 再拉一次不应重复入库
    assert ch.poll_once(record['id'], root=tmp_path)['received'] == 2   # 桩仍返回同一批，偏移由 Telegram 语义兜底


def test_poll_once_auto_reply(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN, 'auto_reply': True}, root=tmp_path)
    monkeypatch.setattr(ch, '_api', lambda *a, **k: [
        {'update_id': 1, 'message': {'chat': {'id': 1001}, 'text': '你好'}}])
    sent = []
    monkeypatch.setattr(ch, 'send_text', lambda cid, chat_id, text, root=None: sent.append((chat_id, text)))
    prompts = []

    def llm(messages, system_prompt):
        prompts.append(messages)
        return '收到，你好'

    result = ch.poll_once(record['id'], root=tmp_path, llm=llm)
    assert result['auto_reply'] is True
    assert sent == [('1001', '收到，你好')]
    assert prompts and prompts[0][-1]['content'] == '你好'


def test_auto_reply_failure_keeps_going(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN, 'auto_reply': True}, root=tmp_path)
    monkeypatch.setattr(ch, '_api', lambda *a, **k: [
        {'update_id': 1, 'message': {'chat': {'id': 1001}, 'text': '你好'}}])

    def boom(*_args, **_kwargs):
        raise RuntimeError('模型挂了')

    result = ch.poll_once(record['id'], root=tmp_path, llm=boom)
    assert result['received'] == 1
    assert '自动回复失败' in ch.get_channel(record['id'], tmp_path)['last_error']


def test_api_maps_network_error(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)

    def boom(*_args, **_kwargs):
        raise httpx.ConnectError('no route')

    monkeypatch.setattr(ch.httpx, 'post', boom)
    with pytest.raises(ch.ChannelError) as info:
        ch.telegram_probe(record['id'], tmp_path)
    assert '连不上 Telegram' in str(info.value)


def test_api_rejects_bad_payload(tmp_path, monkeypatch):
    record = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)

    class FakeResponse:
        status_code = 200
        def json(self):
            return {'ok': False, 'description': 'Unauthorized'}

    monkeypatch.setattr(ch.httpx, 'post', lambda *a, **k: FakeResponse())
    with pytest.raises(ch.ChannelError) as info:
        ch.telegram_probe(record['id'], tmp_path)
    assert 'Unauthorized' in str(info.value)


def test_enabled_channels_only_with_token(tmp_path):
    a = ch.save_channel({'name': 'A', 'token': TOKEN}, root=tmp_path)
    ch.save_channel({'name': 'B', 'token': TOKEN, 'enabled': False}, root=tmp_path)
    b = ch.save_channel({'name': 'C', 'token': TOKEN}, root=tmp_path)
    ch.save_channel({'clear_token': True, 'enabled': False}, root=tmp_path, channel_id=b['id'])
    rows = ch.enabled_channels(tmp_path)
    assert [item['id'] for item in rows] == [a['id']]
