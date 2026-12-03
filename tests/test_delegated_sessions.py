import pytest

from core.delegated_sessions import DelegatedSession, DelegationError, MAX_TURNS


def test_delegation_continues_with_bounded_sanitized_history(tmp_path):
    scope = {'owner': 'alice', 'canvas': 'canvas', 'parent': 'captain', 'member': 'reviewer'}
    with DelegatedSession(tmp_path, **scope) as child:
        session_id = child.session_id
        child.append('password=demo-password', 'Answer contains demo-header', secrets=['demo-header'])

    with DelegatedSession(tmp_path, **scope, latest=True) as child:
        assert child.session_id == session_id
        assert child.history == [
            {'role': 'user', 'content': 'password=[隐藏]'},
            {'role': 'assistant', 'content': 'Answer contains [隐藏]'},
        ]
        with pytest.raises(DelegationError, match='正在执行'):
            with DelegatedSession(tmp_path, **scope, session_id=session_id):
                pytest.fail('concurrent child executed')

    for index in range(MAX_TURNS):
        with DelegatedSession(tmp_path, **scope, session_id=session_id) as child:
            child.append(f'Question {index}', 'x' * 3000)

    with DelegatedSession(tmp_path, **scope, latest=True) as child:
        assert len(child.history) == 2 * MAX_TURNS
        assert child.history[0]['content'] == 'Question 0'
        assert child.history[-1]['content'] == 'x' * 2000


def test_delegation_rechecks_scope_and_readonly_authority(tmp_path):
    scope = {'owner': 'alice', 'canvas': 'canvas', 'parent': 'captain', 'member': 'reviewer'}
    with DelegatedSession(tmp_path, **scope, readonly=True) as child:
        child.append('Question', 'Answer')
        session_id = child.session_id

    for key in scope:
        other_scope = {**scope, key: 'other'}
        with pytest.raises(DelegationError, match='不存在或无权访问'):
            with DelegatedSession(tmp_path, **other_scope, session_id=session_id, readonly=True):
                pytest.fail('cross-scope child executed')
    with pytest.raises(DelegationError, match='只读子会话'):
        with DelegatedSession(tmp_path, **scope, latest=True):
            pytest.fail('read-only child was promoted')


def test_delegation_close_keeps_history_and_blocks_resume(tmp_path):
    import json

    scope = {'owner': 'alice', 'canvas': 'canvas', 'parent': 'captain', 'member': 'reviewer'}
    with DelegatedSession(tmp_path, **scope) as child:
        child.append('Question', 'Answer')
        session_id = child.session_id
    with DelegatedSession(tmp_path, **scope, session_id=session_id, readonly=True) as child:
        child.close()
    state = json.loads(next(tmp_path.rglob(f'{session_id}.json')).read_text(encoding='utf-8'))
    assert state['closed'] is True and state['history'][-1]['content'] == 'Answer'
    for selector in ({'session_id': session_id}, {'latest': True}):
        with pytest.raises(DelegationError, match='已结束'):
            with DelegatedSession(tmp_path, **scope, **selector):
                pytest.fail('closed child executed')
