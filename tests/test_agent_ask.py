"""结构化追问（ask_user）的表单校验、挂起/回填与回填接口。"""

import asyncio
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from core import agent_ask
from routers import chat as chat_router

FORM = {
    'title': '出图前确认风格',
    'note': '选好我就直接出',
    'fields': [
        {'key': 'style', 'label': '风格', 'type': 'select', 'options': ['国风', '赛博']},
        {'key': 'count', 'label': '张数', 'type': 'text'},
        {'key': 'extras', 'label': '附加', 'type': 'multi', 'options': ['加水印', '去背景'], 'required': False},
        {'key': 'ok', 'label': '可以开始', 'type': 'confirm'},
    ],
}


class NormalizeTests(unittest.TestCase):
    def test_normalize_keeps_fields_and_marks_required(self):
        form = agent_ask.normalize(FORM)
        self.assertEqual(form['title'], '出图前确认风格')
        self.assertEqual([item['key'] for item in form['fields']], ['style', 'count', 'extras', 'ok'])
        self.assertFalse(form['fields'][2]['required'])

    def test_rejects_bad_payload(self):
        for payload in ({}, {'title': 'x', 'fields': []},
                        {'title': 'x', 'fields': [{'key': 'bad key', 'label': 'x', 'type': 'text'}]},
                        {'title': 'x', 'fields': [{'key': 'a', 'label': 'x', 'type': 'select'}]},
                        {'title': 'x', 'fields': [{'key': 'a', 'label': 'x', 'type': 'nope'}]}):
            with self.assertRaises(ValueError):
                agent_ask.normalize(payload)

    def test_rejects_duplicate_keys(self):
        with self.assertRaises(ValueError):
            agent_ask.normalize({'title': 'x', 'fields': [
                {'key': 'a', 'label': 'A', 'type': 'text'},
                {'key': 'a', 'label': 'B', 'type': 'text'}]})


class PendingAskTests(unittest.TestCase):
    def tearDown(self):
        for form_id in list(agent_ask._PENDING):
            agent_ask.close(form_id)

    def test_resolve_delivers_answers(self):
        async def scenario():
            pending = agent_ask.open_ask('conv-1', FORM)
            asyncio.get_running_loop().call_soon(
                lambda: agent_ask.resolve(pending.id, {'style': '国风', 'count': '2', 'ok': '是'}))
            return await agent_ask.wait_ask(pending, timeout=2)

        answers = asyncio.run(scenario())
        self.assertEqual(answers['style'], '国风')
        self.assertEqual(answers['count'], '2')
        self.assertEqual(answers['extras'], [])
        self.assertEqual(agent_ask._PENDING, {})

    def test_missing_required_is_rejected_and_keeps_pending(self):
        async def scenario():
            pending = agent_ask.open_ask('conv-2', FORM)
            with self.assertRaises(ValueError):
                agent_ask.resolve(pending.id, {'style': '国风', 'ok': '是'})
            self.assertFalse(pending.future.done())
            agent_ask.close(pending.id)
            return await agent_ask.wait_ask(pending, timeout=1)

        self.assertIsNone(asyncio.run(scenario()))

    def test_timeout_returns_none_and_cleans_registry(self):
        async def scenario():
            pending = agent_ask.open_ask('conv-3', FORM)
            return await agent_ask.wait_ask(pending, timeout=0.05)

        self.assertIsNone(asyncio.run(scenario()))
        self.assertEqual(agent_ask._PENDING, {})

    def test_close_session_drops_only_that_session(self):
        async def scenario():
            first = agent_ask.open_ask('conv-a', FORM)
            second = agent_ask.open_ask('conv-b', FORM)
            agent_ask.close_session('conv-a')
            self.assertNotIn(first.id, agent_ask._PENDING)
            self.assertIn(second.id, agent_ask._PENDING)
            agent_ask.close(second.id)
            return True

        self.assertTrue(asyncio.run(scenario()))


class AnswerEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}
        self.auth = patch.object(main, 'require_valid_token', lambda token: 'tester')
        self.auth.start()

    def tearDown(self):
        self.auth.stop()

    def test_unknown_form_is_404(self):
        response = self.client.post('/api/chat/ask/nope', json={'answers': {}}, headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_answers_are_forwarded(self):
        with patch.object(agent_ask, 'get_ask', lambda form_id: object()), \
                patch.object(agent_ask, 'resolve', lambda form_id, answers: answers.get('style') == '国风'):
            ok = self.client.post('/api/chat/ask/f1', json={'answers': {'style': '国风'}}, headers=self.headers)
            bad = self.client.post('/api/chat/ask/f1', json={'answers': {'style': 'x'}}, headers=self.headers)
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.json()['ok'])
        self.assertEqual(bad.status_code, 409)

    def test_invalid_answers_are_422(self):
        with patch.object(agent_ask, 'get_ask', lambda form_id: object()), \
                patch.object(agent_ask, 'resolve', side_effect=ValueError('风格必填')):
            response = self.client.post('/api/chat/ask/f2', json={'answers': {}}, headers=self.headers)
        self.assertEqual(response.status_code, 422)
        self.assertIn('风格必填', response.json()['detail'])


if __name__ == '__main__':
    unittest.main()
