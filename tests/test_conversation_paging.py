import ast
import asyncio
import json
import os
from pathlib import Path
import tempfile
import uuid
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def load_function(path, name, context):
    tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    node = next(node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), path, 'exec'), context)
    return context[name]


class ConversationPagingTests(unittest.TestCase):
    def test_fork_copies_through_selected_message_without_live_task_state(self):
        source = {'title': '原始', 'archived_at': 1, 'persona_id': 'artist', 'messages': [
            {'id': 'one', 'role': 'user', 'content': '开始'},
            {'id': 'two', 'role': 'assistant', 'content': '生成结果',
             'pending_generation': {}, 'party': {'run_id': 'original-run'}},
            {'id': 'three', 'role': 'user', 'content': '后续'},
        ]}
        saved = []
        route = load_function('routers/canvas_tasks.py', 'fork_conversation', dict(
            ConversationForkRequest=object, uuid=uuid, _main=SimpleNamespace(
                account_dirname=lambda: 'user', load_conversation=lambda *_: source, now_ms=lambda: 10,
                save_conversation=lambda owner, value: saved.append((owner, value)))))
        forked = asyncio.run(route('original', SimpleNamespace(message_id='two')))['conversation']
        self.assertEqual(forked['messages'], [
            {'id': 'one', 'role': 'user', 'content': '开始'},
            {'id': 'two', 'role': 'assistant', 'content': '生成结果'},
        ])
        self.assertNotIn('archived_at', forked)
        self.assertEqual(forked['persona_id'], 'artist')
        self.assertEqual(forked['forked_from'], {'conversation_id': 'original', 'message_id': 'two'})
        self.assertEqual(saved, [('user', forked)])
        self.assertIn('party', source['messages'][1])

    def test_summary_cache_invalidates_on_write_and_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            context = dict(os=os, json=json, user_dir=lambda _: directory, _conversation_list_cache={})
            listing = load_function('main.py', 'list_conversations', context)
            path = Path(directory) / 'one.json'
            path.write_text(json.dumps({'id': 'one', 'updated_at': 1, 'messages': []}), encoding='utf-8')
            first = listing('user')
            self.assertEqual(listing('user'), first)
            path.write_text(json.dumps({'id': 'one', 'title': 'changed title', 'updated_at': 2}), encoding='utf-8')
            self.assertEqual(listing('user')[0]['title'], 'changed title')
            path.unlink()
            self.assertEqual(listing('user'), [])

    def test_pages_and_legacy_clients(self):
        records = [{'id': str(i)} for i in range(45)]
        context = dict(Request=object, Header=lambda **_: '', _main=SimpleNamespace(
            account_dirname=lambda: 'user', list_conversations=lambda *_, **__: records))
        route = load_function('routers/canvas_tasks.py', 'conversations', context)
        page = asyncio.run(route(None, offset=20, limit=20))
        self.assertEqual(page['conversations'], records[20:40])
        self.assertTrue(page['has_more'])
        self.assertFalse(asyncio.run(route(None, offset=40, limit=20))['has_more'])
        self.assertEqual(asyncio.run(route(None))['conversations'], records)

    def test_workspace_history_includes_party_and_single_persona_conversations(self):
        with tempfile.TemporaryDirectory() as directory:
            context = dict(os=os, json=json, user_dir=lambda _: directory, _conversation_list_cache={})
            listing = load_function('main.py', 'list_conversations', context)
            route = load_function('routers/canvas_tasks.py', 'conversations', dict(
                Request=object, Header=lambda **_: '', _main=SimpleNamespace(
                    account_dirname=lambda: 'user', list_conversations=listing)))
            for position, record in enumerate([
                {'id': 'general'},
                {'id': 'solo', 'persona_id': 'custom:solo'},
                {'id': 'team', 'persona_id': 'custom:captain', 'party_id': 'team'},
                {'id': 'archived', 'persona_id': 'custom:solo', 'archived_at': 1},
            ]):
                record.update(title=record['id'], updated_at=position)
                (Path(directory) / (record['id'] + '.json')).write_text(json.dumps(record), encoding='utf-8')
            self.assertEqual([item['id'] for item in asyncio.run(route(None))['conversations']], ['general'])
            visible = asyncio.run(route(None, limit=20, include_roles=True))['conversations']
            self.assertEqual([item['id'] for item in visible], ['team', 'solo', 'general'])
            archived = asyncio.run(route(None, limit=20, archived=True, include_roles=True))['conversations']
            self.assertEqual([item['id'] for item in archived], ['archived'])

    def test_only_changed_files_are_read(self):
        with tempfile.TemporaryDirectory() as directory:
            context = dict(os=os, json=json, user_dir=lambda _: directory, _conversation_list_cache={})
            listing = load_function('main.py', 'list_conversations', context)
            one, two = Path(directory) / 'one.json', Path(directory) / 'two.json'
            one.write_text(json.dumps({'id': 'one', 'updated_at': 1}), encoding='utf-8')
            two.write_text(json.dumps({'id': 'two', 'updated_at': 2}), encoding='utf-8')
            with patch('builtins.open', wraps=open) as reads:
                listing('user')
                self.assertEqual(reads.call_count, 2)
                reads.reset_mock()
                one.write_text(json.dumps({'id': 'one', 'title': 'changed', 'updated_at': 3}), encoding='utf-8')
                self.assertEqual(listing('user')[0]['id'], 'one')
                self.assertEqual(reads.call_count, 1)
                reads.reset_mock()
                two.unlink()
                self.assertEqual(len(listing('user')), 1)
                self.assertEqual(reads.call_count, 0)


if __name__ == '__main__':
    unittest.main()
