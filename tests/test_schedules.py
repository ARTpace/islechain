import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core import agent_schedule, schedules


class ScheduleCrudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_list_toggle_delete(self):
        record = schedules.create("汇总昨天的改动", "0 9 * * *", persona_id="game:test", root=self.root)
        self.assertTrue(record["enabled"])
        self.assertGreater(record["next_run"], 0)
        self.assertTrue((self.root / "schedules" / (record["id"] + ".json")).is_file())

        items = schedules.list_items(root=self.root)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["key"], record["id"])

        schedules.toggle(record["id"], False, root=self.root)
        self.assertEqual(schedules.list_items(enabled_only=True, root=self.root), [])
        reopened = schedules.toggle(record["id"], True, root=self.root)
        self.assertTrue(reopened["enabled"])
        self.assertEqual(len(schedules.list_items(enabled_only=True, root=self.root)), 1)

        schedules.remove(record["id"], root=self.root)
        self.assertEqual(schedules.list_items(root=self.root), [])

    def test_reject_bad_input(self):
        with self.assertRaises(ValueError):
            schedules.create("", "0 9 * * *", root=self.root)
        with self.assertRaises(ValueError):
            schedules.create("任务", "not a cron", root=self.root)
        with self.assertRaises(ValueError):
            schedules.create("任务", "0 9 * *", root=self.root)
        with self.assertRaises(ValueError):
            schedules.toggle("../etc", True, root=self.root)

    def test_persona_filter(self):
        schedules.create("A 的活", "0 9 * * *", persona_id="game:a", root=self.root)
        schedules.create("B 的活", "30 18 * * *", persona_id="game:b", root=self.root)
        self.assertEqual(len(schedules.list_items(persona_id="game:a", root=self.root)), 1)
        self.assertEqual(len(schedules.list_items(root=self.root)), 2)


class ScheduleTickTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / "ability-library" / "schedules"
        self.folder.mkdir(parents=True)
        self.sent = []
        self._push = patch("core.notifications.push", lambda *a, **k: self.sent.append((a, k)))
        self._push.start()

    def tearDown(self):
        self._push.stop()
        self.tmp.cleanup()

    def record(self):
        path = next(self.folder.glob("*.json"))
        return json.loads(path.read_text(encoding="utf-8"))

    def test_due_task_runs_and_notifies(self):
        from core.agent_schedule import next_cron_run

        key = "a" * 32
        path = self.folder / (key + ".json")
        item = {"id": key, "persona_id": "game:test", "task": "写日报", "interval_minutes": 0,
                "cron": "* * * * *", "utc_offset_minutes": 480, "enabled": True, "status": "pending",
                "result": "", "next_run": next_cron_run("* * * * *", 0, 480)}
        path.write_text(json.dumps(item), encoding="utf-8")

        async def execute(record, library):
            return "日报正文"

        asyncio.run(agent_schedule.tick(self.root, execute, "boot-1", now=item["next_run"] + 1))
        saved = self.record()
        self.assertEqual(saved["status"], "done")
        self.assertEqual(saved["result"], "日报正文")
        self.assertEqual(saved["fail_streak"], 0)
        self.assertTrue(self.sent)

    def test_three_failures_pause_task(self):
        key = "b" * 32
        path = self.folder / (key + ".json")
        item = {"id": key, "persona_id": "game:test", "task": "会失败", "interval_minutes": 1,
                "enabled": True, "status": "pending", "result": "", "next_run": 1000,
                "utc_offset_minutes": 480}
        path.write_text(json.dumps(item), encoding="utf-8")

        async def boom(record, library):
            raise RuntimeError("模型不可用")

        now = 1000
        for _ in range(3):
            asyncio.run(agent_schedule.tick(self.root, boom, "boot-1", now=now))
            now += 120
        saved = self.record()
        self.assertEqual(saved["status"], "error")
        self.assertFalse(saved["enabled"])
        self.assertIn("自动暂停", saved["paused_reason"])
        self.assertEqual(saved["fail_streak"], 3)


class ScheduleToolTests(unittest.TestCase):
    def test_tools_declared(self):
        from core.persona_runtime import fixed_tool_specs

        names = [item["function"]["name"] for item in fixed_tool_specs()]
        for name in ("schedule_create", "schedule_list", "schedule_toggle", "schedule_delete"):
            self.assertIn(name, names)

    def test_dispatch_requires_captain(self):
        from core.agent_runtime import _persona_tool_result
        from core.mcp_tools import MCPError

        with self.assertRaises(MCPError):
            asyncio.run(_persona_tool_result("schedule_create", {"task": "x", "cron": "0 9 * * *"},
                                             {"persona_id": "game:test", "captain": False}, {}))


if __name__ == "__main__":
    unittest.main()
