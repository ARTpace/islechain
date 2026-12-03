import asyncio

import pytest

from core.agent_contracts import PolicyContext, ToolResultStatus
from core.agent_tasks import _json_sandbox_package, selected_task_tools
from core.agent_tools import ToolGateway
from core.party_files import authorize_inputs


@pytest.mark.parametrize('require_native', [False, True])
def test_fixed_task_requires_approval_and_checks_selected_json(tmp_path, require_native, monkeypatch):
    if require_native:
        if _json_sandbox_package() is None:
            pytest.skip('Optional Windows x64 JSON AppContainer package unavailable')
    else:
        monkeypatch.setattr('core.agent_tasks._json_sandbox_package', lambda: None)
    (tmp_path / 'valid.json').write_text('{"name":"safe"}', encoding='utf-8')
    (tmp_path / 'invalid.json').write_text('{', encoding='utf-8')
    (tmp_path / 'unselected.json').write_text('{}', encoding='utf-8')
    selection = authorize_inputs(tmp_path, ['valid.json', 'invalid.json'])
    _, descriptor = next(selected_task_tools(selection))
    gateway = ToolGateway()
    gateway.register(descriptor)
    context = PolicyContext('alice', 'canvas')

    async def execute(name, *, approve=None, task='validate_json'):
        return await gateway.execute('run_task', {'task': task, 'name': name}, context, approve=approve)

    async def grant(_request):
        return {'granted': True}

    async def scenario():
        denied = await execute('valid.json')
        assert denied.status is ToolResultStatus.DENIED
        for name, task in [('unselected.json', 'validate_json'), ('valid.json', 'validate_json && other')]:
            invalid = await execute(name, approve=grant, task=task)
            assert invalid.status is ToolResultStatus.DENIED
        good = await execute('valid.json', approve=grant)
        bad = await execute('invalid.json', approve=grant)
        assert good.status is ToolResultStatus.COMPLETED
        assert good.data == {'untrusted': True, 'name': 'valid.json', 'valid': True}
        assert bad.data == {'untrusted': True, 'name': 'invalid.json', 'valid': False}

    asyncio.run(scenario())


def test_csv_task_checks_shape_and_approved_snapshot(tmp_path):
    data = {
        'good.CSV': b'\xef\xbb\xbfheader,note\r\nhello,"A, B\r\nC"\r\n',
        'ragged.csv': b'a,b\r\n1,2,3\r\n',
        'broken.csv': b'a,b\r\n1,"unfinished',
        'empty.csv': b'\r\n',
        'changed.csv': b'a,b\r\n1,2\r\n',
        'selected.json': b'{}',
    }
    for name, content in data.items():
        (tmp_path / name).write_bytes(content)
    (tmp_path / 'private.csv').write_bytes(b'confidential,text')
    spec, descriptor = next(selected_task_tools(authorize_inputs(tmp_path, list(data))))
    assert spec['function']['parameters']['properties']['task']['enum'] == ['validate_csv', 'validate_json']
    gateway = ToolGateway()
    gateway.register(descriptor)
    context = PolicyContext('alice', 'canvas')

    async def approve(request):
        if request['arguments']['name'] == 'changed.csv':
            (tmp_path / 'changed.csv').write_bytes(b'a,b\r\n3,4\r\n5,6\r\n')
        return {'granted': True}

    async def execute(name, confirmation=approve):
        return await gateway.execute('run_task', {'task': 'validate_csv', 'name': name}, context,
                                     approve=confirmation)

    async def scenario():
        assert (await execute('good.CSV', None)).status is ToolResultStatus.DENIED
        assert (await execute('private.csv')).status is ToolResultStatus.DENIED
        assert (await execute('selected.json')).data == {'error': '校验模板与选定文件格式不匹配'}
        good = await execute('good.CSV')
        assert good.data == {'untrusted': True, 'name': 'good.CSV', 'valid': True, 'rows': 2, 'columns': 2}
        for name, reason in [('ragged.csv', '各行的列数不一致'), ('broken.csv', 'CSV 格式无效')]:
            bad = await execute(name)
            assert bad.data == {'untrusted': True, 'name': name, 'valid': False, 'line': 2, 'reason': reason}
        assert (await execute('empty.csv')).data['valid'] is False
        changed = await execute('changed.csv')
        assert '资料文件已变化' in changed.data['error']

    asyncio.run(scenario())
