import asyncio
import json

import httpx
import pytest

from core.agent_contracts import PolicyContext, ToolMode
from core.canvas_agent import run_model
from core import party_files
from core.party_files import authorize_inputs


def test_local_file_tools_recheck_application_private_storage(tmp_path, monkeypatch):
    data = tmp_path / 'islechain'
    account = data / 'accounts' / 'owner'
    account.mkdir(parents=True)
    (account / 'notes.json').write_text('{}', encoding='utf-8')
    (data / 'users.json').write_text('{}', encoding='utf-8')
    (data / 'reference.txt').write_text('Public project reference', encoding='utf-8')
    monkeypatch.setattr(party_files, 'user_data_dir', lambda: str(tmp_path / 'old-root'))
    selection = authorize_inputs(account, ['notes.json'])
    monkeypatch.setattr(party_files, 'user_data_dir', lambda: str(data))

    with pytest.raises(ValueError, match='应用私有数据'):
        authorize_inputs(account, ['notes.json'])
    with pytest.raises(ValueError, match='应用私有数据'):
        party_files.read_report_inputs(selection['root'], selection['snapshot'])
    with pytest.raises(ValueError, match='应用私有数据'):
        authorize_inputs(data, ['users.json'])
    public = authorize_inputs(data, ['reference.txt'])
    assert party_files.read_report_inputs(public['root'], public['snapshot'])[0]['text'] == 'Public project reference'


def test_canvas_reads_only_selected_files_in_ask_mode(tmp_path, monkeypatch):
    (tmp_path / 'selected.txt').write_text('Map design brief', encoding='utf-8')
    (tmp_path / 'unselected.txt').write_text('Other brief', encoding='utf-8')
    selection = authorize_inputs(tmp_path, ['selected.txt'])
    calls = [
        ('workspace_list_files', {}),
        ('workspace_read_file', {'name': 'unselected.txt'}),
        ('workspace_read_file', {'name': 'selected.txt'}),
        ('workspace_glob_files', {'pattern': '*.txt'}),
        ('workspace_grep_files', {'text': 'design'}),
    ]
    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        tools = {item['function']['name']: item['function'] for item in payload['tools']}
        assert tools['workspace_read_file']['parameters']['properties']['name']['enum'] == ['selected.txt']
        if len(requests) == 1:
            message = {'role': 'assistant', 'tool_calls': [
                {'id': f'call-{index}', 'type': 'function', 'function': {
                    'name': name, 'arguments': json.dumps(arguments),
                }} for index, (name, arguments) in enumerate(calls)
            ]}
        else:
            files, denied, selected, globbed, found = [json.loads(item['content']) for item in payload['messages'][-5:]]
            assert files == {'untrusted': True, 'files': ['selected.txt']}
            assert denied.get('error') and 'Other brief' not in str(denied)
            assert selected == {'untrusted': True, 'name': 'selected.txt', 'text': 'Map design brief', 'truncated': False}
            assert globbed == files
            assert found == {'untrusted': True, 'matches': [
                {'name': 'selected.txt', 'line': 1, 'text': 'Map design brief'}], 'truncated': False}
            message = {'role': 'assistant', 'content': 'Read finished'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: original(transport=httpx.MockTransport(respond), **options))
    result = asyncio.run(run_model('https://model.example', {}, 'test', [], [],
                                   file_selection=selection, policy_context=PolicyContext('alice', 'canvas', mode=ToolMode.ASK)))
    assert result['text'] == 'Read finished'
    assert len(requests) == 2


def test_canvas_creates_report_only_after_previewed_approval(tmp_path, monkeypatch):
    (tmp_path / 'brief.txt').write_text('Design brief', encoding='utf-8')
    selection = authorize_inputs(tmp_path, ['brief.txt'])
    requests, approvals = [], []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            assert 'workspace_write_report' in {item['function']['name'] for item in payload['tools']}
            message = {'role': 'assistant', 'tool_calls': [
                {'id': f'write-{index}', 'type': 'function', 'function': {'name': 'workspace_write_report',
                    'arguments': json.dumps({'content': content})}}
                for index, content in enumerate(('api_key=hidden-example', '# Agreed report'))]}
        else:
            denied, written = [json.loads(item['content']) for item in payload['messages'][-2:]]
            assert denied['denied'] is True
            assert written['saved'] is True
            message = {'role': 'assistant', 'content': 'Report saved'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    async def approve(details):
        assert not list(tmp_path.glob('*.md'))
        approvals.append(details)
        return {'granted': True}

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: original(transport=httpx.MockTransport(respond), **options))
    result = asyncio.run(run_model('https://model.example', {}, 'test', [], [], approve=approve,
                                   file_selection=selection, policy_context=PolicyContext('alice', 'canvas')))
    assert result['text'] == 'Report saved'
    path, = tmp_path.glob('*.md')
    assert approvals[0]['arguments'] == {'content': '# Agreed report', 'target': str(path)}
    assert len(approvals) == 1 and path.read_text(encoding='utf-8') == '# Agreed report'


def test_canvas_moves_only_selected_file_after_showing_paths(tmp_path, monkeypatch):
    source = tmp_path / 'reference.txt'
    source.write_text('User document', encoding='utf-8')
    other = tmp_path / 'other.txt'
    other.write_text('Out of scope', encoding='utf-8')
    selection = authorize_inputs(tmp_path, [source.name])
    destination = tmp_path / '文档' / source.name
    requests, approvals = [], []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            message = {'role': 'assistant', 'tool_calls': [
                {'id': f'move-{index}', 'type': 'function', 'function': {'name': 'workspace_move_files',
                    'arguments': json.dumps({'names': [name]})}}
                for index, name in enumerate((other.name, source.name))]}
        else:
            denied, moved = [json.loads(item['content']) for item in payload['messages'][-2:]]
            assert denied['denied'] is True
            assert moved['moved'] == 1
            message = {'role': 'assistant', 'content': 'File moved'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    async def approve(details):
        assert source.is_file() and not destination.exists()
        approvals.extend(details['arguments']['moves'])
        return {'granted': True}

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(respond), **options))
    result = asyncio.run(run_model('https://model.example', {}, 'test', [], [], approve=approve,
                                   file_selection=selection, policy_context=PolicyContext('alice', 'canvas')))
    assert result['text'] == 'File moved'
    assert approvals == [{'source': str(source), 'destination': str(destination)}]
    assert not source.exists() and other.is_file() and destination.is_file()


@pytest.mark.parametrize('changed_during_approval', [False, True])
def test_canvas_edits_selected_snapshot_or_leaves_newer_file(tmp_path, monkeypatch, changed_during_approval):
    source = tmp_path / 'notes.txt'
    original_bytes = b'\xef\xbb\xbfTitle\r\nBefore\r\nTail\r\n'
    source.write_bytes(original_bytes)
    selection = authorize_inputs(tmp_path, [source.name])
    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            message = {'role': 'assistant', 'tool_calls': [{'id': 'edit-1', 'type': 'function', 'function': {
                'name': 'workspace_edit_file', 'arguments': json.dumps({'name': source.name, 'before': 'Before', 'after': 'After'})}}]}
        else:
            tool_result = json.loads(payload['messages'][-1]['content'])
            assert bool(tool_result.get('edited')) is not changed_during_approval
            message = {'role': 'assistant', 'content': 'Finished'}
        return httpx.Response(200, json={'choices': [{'message': message}]})

    async def approve(details):
        assert details['arguments'] == {'name': source.name, 'target': str(source), 'before': 'Before', 'after': 'After'}
        assert source.read_bytes() == original_bytes
        if changed_during_approval:
            source.write_bytes(b'Newer user edit')
        return {'granted': True}

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **options: client(transport=httpx.MockTransport(respond), **options))
    result = asyncio.run(run_model('https://model.example', {}, 'test', [], [], approve=approve,
                                   file_selection=selection, policy_context=PolicyContext('alice', 'canvas')))
    assert result['text'] == 'Finished'
    assert source.read_bytes() == (b'Newer user edit' if changed_during_approval else original_bytes.replace(b'Before', b'After'))
    assert list(tmp_path.iterdir()) == [source]
