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
        self.temp = self.root / "temp"
        self.cache = self.root / "cache"
        self.temp_patch = patch.object(data_lifecycle, "temp_dir", return_value=str(self.temp))
        self.cache_patch = patch.object(data_lifecycle, "user_cache_dir", return_value=str(self.cache))
        self.temp_patch.start()
        self.cache_patch.start()

    def tearDown(self):
        self.cache_patch.stop()
        self.temp_patch.stop()
        self.temporary.cleanup()

    def put(self, relative, content="old", age_days=30, root=None):
        path = (root or self.home) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        timestamp = time.time() - age_days * data_lifecycle.DAY
        os.utime(path, (timestamp, timestamp))
        return path

    def test_dry_run_confirmation_and_never_delete_boundaries(self):
        old_temp = self.put("old.tmp", age_days=2, root=self.temp)
        fresh_temp = self.put("fresh.tmp", age_days=0, root=self.temp)
        status = self.put("logs/cli/cli_status_cache.json", "{}", age_days=2)
        state = self.put("logs/cli/cli_state.json", "{}")
        migration = self.put("logs/migrations/old.json", "{}")
        startup = self.put("logs/startup_env.log", "old")
        cli_log = self.put("logs/cli/old.log", "old")
        comfy_log = self.put("logs/comfyui/old.log", "old")
        old_preview = self.put("media_previews/old.png", "preview")
        kept_preview = self.put("media_previews/keep.png", "preview")
        history = self.put("history.json", json.dumps({"url": "/media_previews/keep.png?v=1"}))
        output = self.put("output/old.png", "generated")
        old_cache = self.put("old.bin", "cache", root=self.cache)

        plan = data_lifecycle.plan_cleanup(home=self.home)
        planned = {item["path"] for item in plan["candidates"]}
        self.assertEqual(planned, {str(path) for path in (
            old_temp, status, startup, cli_log, comfy_log, old_preview, old_cache,
        )})
        self.assertFalse((self.home / "logs" / "lifecycle").exists())
        preview = data_lifecycle.plan_cleanup(["previews"], home=self.home)
        self.assertEqual(preview["counts"]["protected"], 1)

        dry_run = data_lifecycle.cleanup(home=self.home)
        self.assertFalse(dry_run["executed"])
        self.assertTrue(old_temp.exists())
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.cleanup(confirm="yes", plan_id=plan["planId"], home=self.home)
        self.assertTrue(old_temp.exists())

        result = data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], home=self.home)
        self.assertTrue(result["executed"])
        self.assertEqual(result["counts"]["failed"], 0)
        for path in (old_temp, status, startup, cli_log, comfy_log, old_preview, old_cache):
            self.assertFalse(path.exists(), path)
        for path in (fresh_temp, state, migration, kept_preview, history, output):
            self.assertTrue(path.exists(), path)
        self.assertTrue((self.home / result["auditFile"]).is_file())

    def test_log_capacity_selects_oldest_inactive_files(self):
        paths = [self.put(f"logs/cli/{index:02}.log", "x", age_days=0) for index in range(25)]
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
        active = self.put("active.tmp", root=self.temp)
        self.put("inactive.tmp", root=self.temp)
        plan = data_lifecycle.plan_cleanup(["temp"], protected_paths=[active], home=self.home)
        self.assertEqual([item["path"] for item in plan["candidates"]], [str(self.temp / "inactive.tmp")])
        self.assertTrue(active.exists())

    def test_changed_file_is_skipped_after_plan(self):
        candidate = self.put("changing.tmp", root=self.temp)
        plan = data_lifecycle.plan_cleanup(["temp"], home=self.home)
        real_write = data_lifecycle._write_audit

        def change_after_start(path, data, replace=False):
            written = real_write(path, data, replace=replace)
            if data.get("status") == "started":
                candidate.write_text("concurrent", encoding="utf-8")
            return written

        with patch.object(data_lifecycle, "_write_audit", side_effect=change_after_start):
            result = data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], home=self.home)
        self.assertEqual(result["counts"]["files"], 0)
        self.assertEqual(result["counts"]["skipped"], 1)
        self.assertEqual(candidate.read_text(encoding="utf-8"), "concurrent")

    def test_plan_change_requires_new_confirmation(self):
        self.put("old.tmp", root=self.temp)
        plan = data_lifecycle.plan_cleanup(["temp"], home=self.home)
        self.put("new.tmp", root=self.temp)
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.cleanup(confirm="CLEAN", plan_id=plan["planId"], home=self.home)
        self.assertTrue((self.temp / "old.tmp").exists())
        self.assertTrue((self.temp / "new.tmp").exists())

    def test_unknown_category_is_rejected(self):
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.plan_cleanup(["output"], home=self.home)

    def test_temp_root_symlink_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        try:
            self.temp.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("当前账户不能创建符号链接")
        with self.assertRaises(data_lifecycle.LifecycleError):
            data_lifecycle.plan_cleanup(["temp"], home=self.home)

    @unittest.skipUnless(os.name == "nt", "Windows junction regression")
    def test_temp_root_junction_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.temp), str(outside)], capture_output=True, text=True)
        if result.returncode:
            self.skipTest("当前账户不能创建目录联接")
        try:
            with self.assertRaises(data_lifecycle.LifecycleError):
                data_lifecycle.plan_cleanup(["temp"], home=self.home)
        finally:
            os.rmdir(self.temp)


if __name__ == "__main__":
    unittest.main()
