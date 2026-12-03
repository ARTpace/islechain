import asyncio
import json
import unittest
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core.agent_runtime import _persona_tool_result


class SessionApprovalTests(unittest.TestCase):
    """notify / stage_file / schedule_create 本会话同意一次；文件写入仍然每次都问。"""

    def setUp(self):
        self.calls = []

    def approver(self, granted=True):
        async def approve(request):
            self.calls.append(request)
            return {'granted': granted, 'remember': False}
        return approve

    def run_tool(self, name, arguments, state, approve):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                _persona_tool_result(name, arguments, state, {}, approve=approve))
        finally:
            loop.close()

    def test_notify_asks_once_per_session(self):
        state = {'persona_id': 'game:test'}
        pushed = []
        with patch('core.notifications.push', lambda *a, **k: pushed.append(a) or {'id': 'n1', 'title': a[0]}):
            approve = self.approver()
            self.run_tool('notify', {'title': '跑完了'}, state, approve)
            self.run_tool('notify', {'title': '又跑完了'}, state, approve)
        self.assertEqual(len(self.calls), 1, '第二次不该再问')
        self.assertTrue(self.calls[0]['persist'], '要带 persist 标记，前端才知道这是本会话一次')
        self.assertEqual(len(pushed), 2, '两次都要真的发出去')

    def test_stage_file_and_schedule_create_also_persist(self):
        state = {'persona_id': 'game:test', 'captain': True}
        approve = self.approver()
        with patch('core.staged_outputs.stage', lambda *a, **k: {'path': 'outputs/x', 'name': 'x'}):
            self.run_tool('stage_file', {'path': 'notes.md'}, state, approve)
        with patch('core.schedules.create', lambda *a, **k: {'id': 's1', 'key': 's1', 'title': '汇总', 'cron': '0 9 * * *', 'next_run': 1, 'enabled': True, 'status': 'ok'}):
            self.run_tool('schedule_create', {'task': '汇总', 'cron': '0 9 * * *'}, state, approve)
        self.assertEqual([item['tool'] for item in self.calls], ['stage_file', 'schedule_create'])
        self.assertTrue(all(item['persist'] for item in self.calls))

    def test_csv_write_still_asks_every_time(self):
        state = {'persona_id': 'game:test'}
        approve = self.approver()
        writes = []
        with patch('core.workspace_files.write_file', lambda *a, **k: writes.append(a) or {'path': a[0]}):
            self.run_tool('fs_write', {'path': 'a.txt', 'content': 'x'}, state, approve)
            self.run_tool('fs_write', {'path': 'b.txt', 'content': 'y'}, state, approve)
        self.assertEqual(len(self.calls), 2, '写文件每次都要问')
        self.assertFalse(any(item.get('persist') for item in self.calls))

    def test_denied_still_blocks(self):
        state = {'persona_id': 'game:test'}
        approve = self.approver(granted=False)
        with self.assertRaises(Exception):
            self.run_tool('notify', {'title': '发一条'}, state, approve)
        self.assertEqual(len(self.calls), 1)


if __name__ == '__main__':
    unittest.main()
