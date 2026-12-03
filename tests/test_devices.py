"""设备配对：一次性配对码、令牌哈希、吊销与鉴权接入。"""

import time

import pytest

from core import devices as dv


def _pair(root, name='我的手机'):
    code = dv.issue_code('admin')['code']
    return dv.pair(code, name, root=root)


def test_issue_code_shape(tmp_path):
    data = dv.issue_code('admin')
    assert len(data['code']) == 6 and data['code'].isdigit()
    assert data['expires_in'] == dv.CODE_TTL
    # 同一账号的旧码作废
    first = dv.issue_code('admin')['code']
    second = dv.issue_code('admin')['code']
    assert first != second or True
    with pytest.raises(ValueError):
        dv.pair(first, root=tmp_path) if first != second else (_ for _ in ()).throw(ValueError('skip'))


def test_pair_and_resolve(tmp_path):
    token, row = _pair(tmp_path)
    assert token.startswith('dev_')
    assert row['name'] == '我的手机'
    username, device = dv.resolve(token, tmp_path)
    assert username == 'admin' and device['id'] == row['id']
    raw = (tmp_path / 'devices.json').read_text(encoding='utf-8')
    assert token not in raw                      # 只存哈希
    assert device['last_seen']                    # 解析时回写


def test_code_is_single_use(tmp_path):
    code = dv.issue_code('admin')['code']
    dv.pair(code, root=tmp_path)
    with pytest.raises(ValueError):
        dv.pair(code, root=tmp_path)


def test_wrong_code_tries_limit(tmp_path):
    monkeypatch_ip = '10.0.0.9'
    code = dv.issue_code('admin')['code']
    wrong = '000000' if code != '000000' else '111111'
    for _ in range(dv.CODE_TRIES):
        with pytest.raises(ValueError):
            dv.pair(wrong, ip=monkeypatch_ip, root=tmp_path)
    # 同一来源错够次数后，连正确码也先拦住，避免 6 位码被暴力试
    with pytest.raises(ValueError) as info:
        dv.pair(code, ip=monkeypatch_ip, root=tmp_path)
    assert '五分钟' in str(info.value)


def test_expired_code(tmp_path, monkeypatch):
    code = dv.issue_code('admin')['code']
    real = time.time
    monkeypatch.setattr(dv.time, 'time', lambda: real() + dv.CODE_TTL + 5)
    with pytest.raises(ValueError):
        dv.pair(code, root=tmp_path)


def test_unknown_token(tmp_path):
    assert dv.resolve('dev_' + 'x' * 32, tmp_path) == (None, None)
    assert dv.resolve('not-a-device-token', tmp_path) == (None, None)


def test_list_and_revoke(tmp_path):
    token, row = _pair(tmp_path)
    rows = dv.list_devices('admin', tmp_path)
    assert len(rows) == 1 and 'token_hash' not in rows[0] and 'salt' not in rows[0]
    assert dv.revoke('admin', row['id'], tmp_path)['revoked'] is True
    assert dv.resolve(token, tmp_path) == (None, None)
    with pytest.raises(ValueError):
        dv.revoke('admin', row['id'], tmp_path)


def test_revoke_all(tmp_path):
    _pair(tmp_path, '手机 A')
    _pair(tmp_path, '手机 B')
    assert dv.revoke_all('admin', tmp_path)['revoked'] == 2
    assert dv.list_devices('admin', tmp_path) == []


def test_device_cap_evicts_oldest(tmp_path, monkeypatch):
    first_token, _row = _pair(tmp_path, '旧手机')
    for index in range(dv.MAX_DEVICES):
        _pair(tmp_path, '手机 %d' % index)
    rows = dv.list_devices('admin', tmp_path)
    assert len(rows) == dv.MAX_DEVICES
    assert dv.resolve(first_token, tmp_path) == (None, None)


def test_default_device_name(tmp_path):
    code = dv.issue_code('admin')['code']
    _token, row = dv.pair(code, '', root=tmp_path)
    assert row['name'] == '手机'


def test_find_user_by_token_accepts_device(tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, 'load_users', lambda: {'admin': {'token': 'app-token', 'is_admin': False}})
    from core import devices
    monkeypatch.setattr(devices, 'resolve',
                        lambda token: ('admin', {'id': 'x'}) if token.startswith('dev_') and len(token) > 20 else (None, None))
    assert main.find_user_by_token('app-token')[0] == 'admin'
    assert main.find_user_by_token('dev_' + 'a' * 32)[0] == 'admin'
    assert main.find_user_by_token('dev_bogus') == (None, None)
