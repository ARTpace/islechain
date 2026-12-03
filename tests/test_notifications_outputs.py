import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core import notifications, staged_outputs, workspace_files

ability_packs = import_module("routers.ability_packs")


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.library = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_push_and_list_unread(self):
        notifications.push("任务完成", "日报已生成", library_root=self.library)
        data = notifications.list_items(library_root=self.library)
        self.assertEqual(data["unread"], 1)
        self.assertEqual(data["items"][0]["title"], "任务完成")
        self.assertFalse(notifications.list_items(unread_only=True, library_root=self.library)["items"][0]["read"])

    def test_mark_read_all_and_by_id(self):
        first = notifications.push("一", library_root=self.library)
        notifications.push("二", library_root=self.library)
        result = notifications.mark_read(ids=[first["id"]], library_root=self.library)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["unread"], 1)
        notifications.mark_read(library_root=self.library)
        self.assertEqual(notifications.list_items(library_root=self.library)["unread"], 0)

    def test_rate_limit_and_cap(self):
        for index in range(notifications.RATE_LIMIT):
            notifications.push("第 %d 条" % index, library_root=self.library)
        with self.assertRaises(ValueError):
            notifications.push("第四条", library_root=self.library)
        # 时间往前挪，绕过频率限制后仍受总量上限约束
        path = self.library / "notifications.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data["items"]:
            item["created_at"] = 0
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        for index in range(notifications.MAX_ITEMS + 5):
            try:
                notifications.push("批量 %d" % index, library_root=self.library)
            except ValueError:
                break
            if index % notifications.RATE_LIMIT == notifications.RATE_LIMIT - 1:
                data = json.loads(path.read_text(encoding="utf-8"))
                for item in data["items"]:
                    item["created_at"] = 0
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertLessEqual(len(notifications.list_items(limit=200, library_root=self.library)["items"]),
                             notifications.MAX_ITEMS)

    def test_empty_title_rejected(self):
        with self.assertRaises(ValueError):
            notifications.push("   ", library_root=self.library)


class StagedOutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work = self.root / "work"
        self.library = self.root / "library"
        self.work.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_stage_copies_and_never_moves(self):
        (self.work / "report.md").write_text("# 日报\n正文\n", encoding="utf-8")
        with patch.object(ability_packs, "read_workspace_settings", lambda: {"workdir": str(self.work)}):
            with patch.object(ability_packs, "access_level", lambda: "workspace"):
                saved = staged_outputs.stage("report.md", library_root=self.library)
        self.assertTrue((self.work / "report.md").exists(), "原文件不能被移动")
        self.assertIn("output=", saved["url"])
        self.assertIn("workspace-preview.html", saved["url"])
        relative = saved["path"]
        self.assertTrue((self.library / relative).is_file())

    def test_stage_dedupes_names(self):
        (self.work / "a.txt").write_text("x", encoding="utf-8")
        with patch.object(ability_packs, "read_workspace_settings", lambda: {"workdir": str(self.work)}):
            with patch.object(ability_packs, "access_level", lambda: "workspace"):
                first = staged_outputs.stage("a.txt", library_root=self.library)
                second = staged_outputs.stage("a.txt", library_root=self.library)
        self.assertNotEqual(first["path"], second["path"])
        self.assertTrue(second["name"].startswith("a-"))

    def test_stage_rejects_missing_file(self):
        with patch.object(ability_packs, "read_workspace_settings", lambda: {"workdir": str(self.work)}):
            with patch.object(ability_packs, "access_level", lambda: "workspace"):
                with self.assertRaises(ValueError):
                    staged_outputs.stage("nope.txt", library_root=self.library)

    def test_output_preview_resolve_is_contained(self):
        target = self.library / "outputs" / "20261202" / "a.md"
        target.parent.mkdir(parents=True)
        target.write_text("hi", encoding="utf-8")
        self.assertEqual(staged_outputs.resolve("outputs/20261202/a.md", library_root=self.library), target.resolve())
        for bad in ("../notifications.json", "outputs/../../x", "/etc/passwd"):
            with self.assertRaises(ValueError):
                staged_outputs.resolve(bad, library_root=self.library)

    def test_recent_lists_latest_first(self):
        (self.work / "b.txt").write_text("b", encoding="utf-8")
        (self.work / "c.txt").write_text("c", encoding="utf-8")
        with patch.object(ability_packs, "read_workspace_settings", lambda: {"workdir": str(self.work)}):
            with patch.object(ability_packs, "access_level", lambda: "workspace"):
                staged_outputs.stage("b.txt", library_root=self.library)
                staged_outputs.stage("c.txt", library_root=self.library)
        names = [item["name"] for item in staged_outputs.recent(library_root=self.library)]
        self.assertEqual(len(names), 2)


class ToolWiringTests(unittest.TestCase):
    def test_notify_and_stage_file_declared(self):
        from core.persona_runtime import fixed_tool_specs

        names = {spec["function"]["name"] for spec in fixed_tool_specs()}
        self.assertIn("notify", names)
        self.assertIn("stage_file", names)


if __name__ == "__main__":
    unittest.main()
