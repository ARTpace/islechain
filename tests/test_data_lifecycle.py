import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_lifecycle


class DataLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def put(self, relative, content="old", age_days=30, root=None):
        path = (root or self.home) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        timestamp = time.time() - age_days * data_lifecycle.DAY
        os.utime(path, (timestamp, timestamp))
        return path

    def test_dry_run_confirmation_and_never_delete_boundaries(self):
        startup = self.put("logs/startup_env.log", "old")
        cli_log = self.put("logs/cli/cli-old.log", "old")
        comfy_log = self.put("logs/comfyui/comfyui-old.log", "old")
        old_preview = self.put("media_previews/old.png", "preview")
        kept_preview = self.put("media_previews/keep.webp", "preview")
        history = self.put("history.json", json.dumps({"url": "/media_previews/keep.webp?v=1"}))
        output = self.put("output/old.png", "generated")
        temp = self.put("temp/old.tmp", "temporary", root=self.root)
        cache = self.put("cache/old.bin", "cache", root=self.root)
        status = self.put("logs/cli/cli_status_cache.json", "{}")
        state = self.put("logs/cli/cli_state.json", "{}")
        migration = self.put("logs/migrations/old.json", "{}")
        unknown_log = self.put("logs/cli/unknown.log", "unknown")
        preview_temp = self.put("media_previews/old.png.tmp", "partial")

        plan = data_lifecycle.plan_cleanup(home=self.home)
        self.assertIn("agent-runs", plan["neverDelete"])
        planned = {item["path"] for item in plan["candidates"]}
        self.assertEqual(planned, {str(path) for path in (
            startup, cli_log, comfy_log, old_preview,
        )})
        self.assertFalse((self.home / "logs" / "lifecycle").exists())
        preview = data_lifecycle.plan_cleanup(["previews"], home=self.home)
        self.assertEqual(preview["counts"]["protected"], 1)

        dry_run = data_lifecycle.cleanup(home=self.home)
        self.assertFalse(dry_run["executed"])
        self.assertTrue(cli_log.exists())
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.cleanup(confirm="yes", plan_id=plan["planId"], home=self.home)
        self.assertTrue(cli_log.exists())

        result = data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], home=self.home)
        self.assertTrue(result["executed"])
        self.assertEqual(result["counts"]["failed"], 0)
        for path in (startup, cli_log, comfy_log, old_preview):
            self.assertFalse(path.exists(), path)
        for path in (kept_preview, history, output, temp, cache, status, state,
                     migration, unknown_log, preview_temp):
            self.assertTrue(path.exists(), path)
        self.assertTrue((self.home / result["auditFile"]).is_file())

    def test_log_capacity_selects_oldest_inactive_files(self):
        paths = [self.put(f"logs/cli/cli-{index:02}.log", "x", age_days=0) for index in range(25)]
        now = time.time()
        for index, path in enumerate(paths):
            timestamp = now - index
            os.utime(path, (timestamp, timestamp))
        plan = data_lifecycle.plan_cleanup(["logs"], home=self.home)
        self.assertEqual(plan["counts"]["files"], 5)
        self.assertEqual([item["path"] for item in plan["candidates"]], [str(path) for path in reversed(paths[-5:])])
        self.assertTrue(all(item["reason"] == "capacity" for item in plan["candidates"]))

    def test_bad_media_reference_disables_preview_deletion(self):
        preview = self.put("media_previews/old.png", "preview")
        self.put("history.json", "{broken")
        plan = data_lifecycle.plan_cleanup(["previews"], home=self.home)
        category = plan["categories"][0]
        self.assertFalse(category["deletionEnabled"])
        self.assertEqual(plan["counts"]["files"], 0)
        self.assertEqual(plan["counts"]["protected"], 1)
        self.assertTrue(preview.exists())
        self.assertTrue(plan["warnings"])

    def test_active_paths_are_protected(self):
        active = self.put("logs/active.log")
        self.put("logs/inactive.log")
        plan = data_lifecycle.plan_cleanup(["logs"], protected_paths=[active], home=self.home)
        self.assertEqual([item["path"] for item in plan["candidates"]], [str(self.home / "logs" / "inactive.log")])
        self.assertTrue(active.exists())

    def test_changed_file_is_skipped_after_plan(self):
        candidate = self.put("logs/changing.log")
        plan = data_lifecycle.plan_cleanup(["logs"], home=self.home)
        real_write = data_lifecycle._write_audit

        def change_after_start(path, data, replace=False):
            written = real_write(path, data, replace=replace)
            if data.get("status") == "started":
                candidate.write_text("concurrent", encoding="utf-8")
            return written

        with patch.object(data_lifecycle, "_write_audit", side_effect=change_after_start):
            result = data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], categories=["logs"], home=self.home)
        self.assertEqual(result["counts"]["files"], 0)
        self.assertEqual(result["counts"]["skipped"], 1)
        self.assertEqual(candidate.read_text(encoding="utf-8"), "concurrent")

    def test_plan_change_requires_new_confirmation(self):
        self.put("logs/old.log")
        plan = data_lifecycle.plan_cleanup(["logs"], home=self.home)
        self.put("logs/new.log")
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], categories=["logs"], home=self.home)
        self.assertTrue((self.home / "logs" / "old.log").exists())
        self.assertTrue((self.home / "logs" / "new.log").exists())

    def test_activity_started_after_plan_requires_new_confirmation(self):
        log = self.put("logs/old.log")
        activity = {"active": False}

        def protected_paths():
            return [self.home / "logs"] if activity["active"] else []

        plan = data_lifecycle.plan_cleanup(["logs"], protected_paths=protected_paths, home=self.home)
        activity["active"] = True
        with self.assertRaisesRegex(data_lifecycle.LifecycleError, "清理计划已变化"):
            data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], categories=["logs"],
                                   protected_paths=protected_paths, home=self.home)
        self.assertTrue(log.exists())

    def test_unknown_category_is_rejected(self):
        for category in ("output", "temp", "cache", "cli-status-cache"):
            with self.subTest(category=category), self.assertRaises(data_lifecycle.LifecycleError):
                data_lifecycle.plan_cleanup([category], home=self.home)

    def test_activity_probe_failure_blocks_plan_and_deletion(self):
        log = self.put("logs/old.log")

        def unavailable():
            raise RuntimeError("registry unavailable")

        with self.assertRaisesRegex(data_lifecycle.LifecycleError, "无法确认活动任务状态"):
            data_lifecycle.plan_cleanup(["logs"], protected_paths=unavailable, home=self.home)
        with self.assertRaisesRegex(data_lifecycle.LifecycleError, "无法确认活动任务状态"):
            data_lifecycle.cleanup(confirm="CLEAN", plan_id="unused", protected_paths=unavailable, home=self.home)
        self.assertTrue(log.exists())
        self.assertFalse((self.home / "logs" / "lifecycle").exists())

    def test_logs_root_symlink_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        try:
            (self.home / "logs").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("当前账户不能创建符号链接")
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.plan_cleanup(["logs"], home=self.home)

    @unittest.skipUnless(os.name == "nt", "Windows junction regression")
    def test_logs_root_junction_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.home / "logs"), str(outside)], capture_output=True, text=True)
        if result.returncode:
            self.skipTest("当前账户不能创建目录联接")
        try:
            with self.assertRaises(data_lifecycle.LifecycleError):
                data_lifecycle.plan_cleanup(["logs"], home=self.home)
        finally:
            os.rmdir(self.home / "logs")


if __name__ == "__main__":
    unittest.main()
