"""子代理会话预览接口：单步全文，不受列表截断影响。"""
import asyncio
import importlib

import pytest
from fastapi import HTTPException


def _run(result):
    return {
        'id': 'run-1', 'status': 'running', 'party_name': '验收小队', 'task': '画一张冰川原画',
        'summary': '', 'steps': [
            {'id': 's1', 'title': '定风格', 'owner': 'art', 'ownerName': '画师', 'kind': 'work',
             'status': 'done', 'brief': '色板与光源', 'result': '短结果', 'error': '',
             'model': 'agnes-2.5-flash', 'artifacts': [], 'approval': {}},
            {'id': 's2', 'title': '出图', 'owner': 'draw', 'ownerName': '出图员', 'kind': 'image',
             'status': 'running', 'brief': '按色板出图', 'result': result, 'error': '',
             'model': '', 'artifacts': [{'name': 'a.png', 'url': '/files/a.png'}],
             'approval': {'state': 'open', 'tool': 'gen_image', 'fingerprint': 'secret'}},
        ],
    }


def _routes(monkeypatch, run):
    import main  # noqa: F401  先初始化主模块，routers.party_chat 依赖它
    module = importlib.import_module('routers.party_chat')
    monkeypatch.setattr(module, '_load', lambda run_id: run)
    return module


def test_step_preview_returns_untruncated_text(monkeypatch):
    long_text = '结果' * 2000
    routes = _routes(monkeypatch, _run(long_text))
    data = asyncio.run(routes.party_run_step('run-1', 's2', None))
    assert len(data['step']['result']) == len(long_text)
    assert data['step']['ownerName'] == '出图员'
    assert data['run_status'] == 'running'
    assert data['step']['artifacts'][0]['name'] == 'a.png'


def test_step_preview_hides_approval_fingerprint(monkeypatch):
    routes = _routes(monkeypatch, _run('ok'))
    data = asyncio.run(routes.party_run_step('run-1', 's2', None))
    assert data['step']['approval']['tool'] == 'gen_image'
    assert 'fingerprint' not in data['step']['approval']


def test_step_preview_missing_step(monkeypatch):
    routes = _routes(monkeypatch, _run('ok'))
    with pytest.raises(HTTPException) as info:
        asyncio.run(routes.party_run_step('run-1', 'nope', None))
    assert info.value.status_code == 404
