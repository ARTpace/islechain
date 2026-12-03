"""上下文预算与压缩：估算、切历史、附件瘦身、context / compact 接口。

只测纯逻辑和一个假的会话存储，不启服务、不请求模型。
"""
import importlib
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from core import context_window

canvas_tasks = importlib.import_module('routers.canvas_tasks')


def _conv(messages, **extra):
    data = {'id': 'c1', 'title': '测试', 'created_at': 1, 'updated_at': 1, 'messages': messages}
    data.update(extra)
    return data


def _pair(index, size=40):
    text = ('第 %d 轮的问题：' % index) + '问' * size
    answer = ('第 %d 轮的回答：' % index) + '答' * size
    return [{'id': 'u%d' % index, 'role': 'user', 'content': text},
            {'id': 'a%d' % index, 'role': 'assistant', 'content': answer}]


class EstimateTests(unittest.TestCase):
    def test_cjk_costs_more_than_ascii(self):
        self.assertEqual(context_window.estimate_text_tokens('中文四个字'), 5)
        self.assertEqual(context_window.estimate_text_tokens('abcdefgh'), 2)
        self.assertEqual(context_window.estimate_text_tokens(''), 0)
        self.assertEqual(context_window.estimate_text_tokens(None), 0)

    def test_window_table_and_default(self):
        self.assertEqual(context_window.model_window('claude-sonnet-4'), 200000)
        self.assertEqual(context_window.model_window('qwen-max'), 131072)
        self.assertEqual(context_window.model_window('unknown-model'), context_window.DEFAULT_WINDOW)

    def test_budgets_leave_output_room(self):
        plan = context_window.budgets(128000)
        self.assertLess(plan['usable'], 128000)
        self.assertLess(plan['keep_recent'], plan['usable'])
        self.assertLess(plan['compact_at'], plan['usable'])

    def test_message_tokens_count_images_and_docs(self):
        plain = {'role': 'user', 'content': '短句'}
        with_image = {'role': 'user', 'content': [{'type': 'text', 'text': '看图'},
                                                  {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + 'A' * 800}}]}
        with_doc = {'role': 'user', 'content': '看文档', 'documents': [{'name': '方案.md'}]}
        self.assertLess(context_window.estimate_message_tokens(plain),
                        context_window.estimate_message_tokens(with_image))
        self.assertLess(context_window.estimate_message_tokens(plain),
                        context_window.estimate_message_tokens(with_doc))


class PlanHistoryTests(unittest.TestCase):
    def test_keeps_whole_pairs_and_drops_old_tail(self):
        messages = []
        for index in range(80):
            messages.extend(_pair(index))
        plan = context_window.plan_history(messages, window=8000, pair_aligned=True)
        self.assertTrue(plan['older'])
        self.assertTrue(plan['recent'])
        # 留下来的必须从 user 开始、成对出现
        self.assertEqual(plan['recent'][0]['role'], 'user')
        self.assertEqual(len(plan['recent']) % 2, 0)
        self.assertEqual(plan['older'] + plan['recent'], messages)

    def test_always_keeps_current_message(self):
        huge = '巨' * 40000
        messages = [{'id': 'u1', 'role': 'user', 'content': huge}]
        plan = context_window.plan_history(messages, window=8000)
        self.assertEqual([item['id'] for item in plan['recent']], ['u1'])

    def test_non_persona_cut_can_be_mid_pair(self):
        messages = [_pair(i) for i in range(40)]
        flat = [item for pair in messages for item in pair]
        plan = context_window.plan_history(flat, window=8000, pair_aligned=False)
        self.assertEqual(plan['older'] + plan['recent'], flat)
        self.assertLessEqual(plan['tokens'], context_window.budgets(8000)['keep_recent'] * 2)


class CompactionSignalTests(unittest.TestCase):
    def test_needs_enough_messages_and_tokens(self):
        small = [{'role': 'user', 'content': '短'}]
        self.assertFalse(context_window.needs_compaction(small, tokens=1))
        many = [{'role': 'user', 'content': '这是一段够长的历史内容' * 20} for _ in range(6)]
        self.assertTrue(context_window.needs_compaction(many, tokens=2000))
        self.assertTrue(context_window.needs_compaction(
            [{'role': 'user', 'content': '短'} for _ in range(8)], tokens=0))


class RecordToUpstreamTests(unittest.TestCase):
    def test_history_docs_become_digest(self):
        record = {'role': 'user', 'content': '总结一下', 'documents': [
            {'name': '年报.pdf', 'text': '正' * 5000, 'meta': '12 页'}]}
        digest = main.upstream_message_from_record(record)
        text = ''.join(part['text'] for part in digest['content'] if part['type'] == 'text')
        self.assertIn('历史附件', text)
        self.assertIn('共 5000 字', text)
        self.assertLess(len(text), 400)

        full = main.upstream_message_from_record(record, full_docs=True)
        body = ''.join(part['text'] for part in full['content'] if part['type'] == 'text')
        self.assertIn('正' * 1000, body)
        self.assertGreater(len(body), 5000)

    def test_history_images_become_placeholder(self):
        record = {'role': 'user', 'content': '看图', 'attachments': [{'url': 'https://x/y.png'}, {'url': 'https://x/z.png'}]}
        msg = main.upstream_message_from_record(record)
        self.assertTrue(all(part['type'] == 'text' for part in msg['content']))
        joined = ''.join(part['text'] for part in msg['content'] if part['type'] == 'text')
        self.assertIn('2 张图', joined)


class ContextEndpointTests(unittest.TestCase):
    def setUp(self):
        self.conversation = _conv([item for i in range(6) for item in _pair(i)])
        self.saved = []
        self.client = TestClient(main.app)
        self.headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}
        self.patches = [
            patch.object(main, 'account_dirname', lambda *a, **k: 'tester'),
            patch.object(main, 'load_conversation', lambda user, cid: self.conversation),
            patch.object(main, 'save_conversation', lambda user, conv, **k: self.saved.append(conv)),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_context_reports_tokens_and_percent(self):
        response = self.client.get('/api/conversations/c1/context?model=gpt-4o&system_chars=2000',
                                   headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertGreater(data['tokens'], 0)
        self.assertEqual(data['window'], 128000)
        self.assertEqual(data['turns'], 6)
        self.assertEqual(data['messages'], 12)
        self.assertIn('summary', data)
        self.assertTrue(0 <= data['percent'] <= 100)

    def test_context_unknown_conversation_is_404(self):
        with patch.object(main, 'load_conversation', side_effect=main.HTTPException(status_code=404, detail='没有这条对话')):
            response = self.client.get('/api/conversations/nope/context', headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_compact_stores_summary(self):
        async def fake_llm(payload):
            return {'text': '用户在做上下文压缩，决定按 token 算。'}

        with patch.object(canvas_tasks, 'canvas_llm', fake_llm):
            response = self.client.post('/api/conversations/c1/context/compact',
                                        headers=self.headers,
                                        json={'provider': 'comfly', 'model': 'gpt-4o', 'keep_ratio': 0.2})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data['ok'])
        self.assertGreaterEqual(data['compacted'], 4)
        self.assertLessEqual(data['kept'], 4)
        stored = self.conversation['history_summary']
        self.assertEqual(stored['count'], data['compacted'])
        self.assertIn('上下文压缩', stored['text'])
        self.assertTrue(stored['digest'])

    def test_compact_rejects_short_conversation(self):
        self.conversation['messages'] = _pair(0)
        response = self.client.post('/api/conversations/c1/context/compact', headers=self.headers, json={})
        self.assertEqual(response.status_code, 422)

    def test_compact_reports_model_failure(self):
        async def broken_llm(payload):
            raise main.HTTPException(status_code=400, detail='模型不可用')

        with patch.object(canvas_tasks, 'canvas_llm', broken_llm):
            response = self.client.post('/api/conversations/c1/context/compact', headers=self.headers, json={})
        self.assertEqual(response.status_code, 502)
        self.assertIn('压缩失败', response.json()['detail'])

    def test_context_reports_breakdown_blocks_and_nudge(self):
        self.conversation['history_summary'] = {
            'count': 6, 'text': '较早的讨论：按 token 算历史。', 'digest': 'x', 'at': 1,
            'blocks': [{'id': 'b1', 'start': 0, 'end': 6, 'tokens': 4000, 'chars': 16,
                        'topic': '按 token 算历史', 'at': 1, 'active': True,
                        'snapshot': '较早的讨论：按 token 算历史。', 'digest': 'x'}]}
        data = self.client.get('/api/conversations/c1/context?model=gpt-4o&system_chars=2000',
                               headers=self.headers).json()
        self.assertEqual([row['key'] for row in data['breakdown']],
                         ['system', 'summary', 'media', 'text'])
        self.assertEqual(data['blocks'][0]['id'], 'b1')
        self.assertTrue(data['blocks'][0]['latest'])
        self.assertEqual(data['blocks'][0]['topic'], '按 token 算历史')
        self.assertIn('remaining', data['nudge'])
        self.assertGreaterEqual(data['session']['tokens'], data['tokens'])
        self.assertEqual(data['session']['messages'], 12)

    def test_compact_then_decompress_latest_block(self):
        async def fake_llm(payload):
            return {'text': '用户在做上下文压缩，决定按 token 算。'}

        with patch.object(canvas_tasks, 'canvas_llm', fake_llm):
            self.client.post('/api/conversations/c1/context/compact', headers=self.headers,
                             json={'model': 'gpt-4o', 'keep_ratio': 0.2})
        stored = self.conversation['history_summary']
        self.assertEqual(len(stored['blocks']), 1)
        self.assertGreater(stored['blocks'][0]['tokens'], 0)
        response = self.client.post('/api/conversations/c1/context/decompress', headers=self.headers,
                                    json={'block_id': 'b1'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['expanded'], 'b1')
        self.assertNotIn('history_summary', self.conversation)
        self.assertEqual(self.conversation['messages'][0]['role'], 'user')

    def test_decompress_rejects_legacy_summary(self):
        self.conversation['history_summary'] = {'count': 6, 'text': '老摘要', 'digest': 'x', 'at': 1}
        response = self.client.post('/api/conversations/c1/context/decompress', headers=self.headers, json={})
        self.assertEqual(response.status_code, 422)
        self.assertIn('分块之前', response.json()['detail'])

    def test_decompress_requires_blocks(self):
        response = self.client.post('/api/conversations/c1/context/decompress', headers=self.headers, json={})
        self.assertEqual(response.status_code, 422)


if __name__ == '__main__':
    unittest.main()
