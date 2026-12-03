import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core import checkpoints, workspace_files

ability_packs = import_module("routers.ability_packs")


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "checkpoints"
        self.work = Path(self.tmp.name) / "work"
        self.work.mkdir(parents=True, exist_ok=True)
        self._root_patch = patch.object(checkpoints, "root", lambda library_root=None: self.root)
        self._root_patch.start()
        self._settings_patch = patch.object(
            ability_packs, "read_workspace_settings", lambda: {"workdir": str(self.work)}
        )
        self._settings_patch.start()
        self._access_patch = patch.object(ability_packs, "access_level", lambda: "workspace")
        self._access_patch.start()

    def tearDown(self):
        self._access_patch.stop()
        self._settings_patch.stop()
        self._root_patch.stop()
        self.tmp.cleanup()

    def write(self, name, text, owner="game:test"):
        return workspace_files.write_file(name, text, owner=owner, tool="fs_write")

    def test_overwrite_then_undo_restores_bytes(self):
        target = self.work / "note.md"
        target.write_text("原始内容\n第二行\n", encoding="utf-8")
        before = target.read_bytes()
        self.write("note.md", "被 AI 改了\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "被 AI 改了\n")
        result = checkpoints.undo("note.md", owner="game:test")
        self.assertEqual(len(result["undone"]), 1)
        self.assertEqual(target.read_bytes(), before)

    def test_undo_created_file_deletes_it(self):
        self.write("deep/dir/new.txt", "新文件")
        target = self.work / "deep" / "dir" / "new.txt"
        self.assertTrue(target.is_file())
        checkpoints.undo("deep/dir/new.txt", owner="game:test")
        self.assertFalse(target.exists())
        self.assertFalse((self.work / "deep").exists())

    def test_two_writes_undo_one_by_one(self):
        target = self.work / "a.txt"
        target.write_text("v0", encoding="utf-8")
        self.write("a.txt", "v1")
        self.write("a.txt", "v2")
        checkpoints.undo("a.txt", owner="game:test")
        self.assertEqual(target.read_text(encoding="utf-8"), "v1")
        checkpoints.undo("a.txt", owner="game:test")
        self.assertEqual(target.read_text(encoding="utf-8"), "v0")

    def test_undo_without_path_rolls_back_whole_run(self):
        (self.work / "one.txt").write_text("旧一", encoding="utf-8")
        self.write("one.txt", "新一")
        self.write("two.txt", "新二")
        result = checkpoints.undo(owner="game:test")
        self.assertEqual(len(result["undone"]), 2)
        self.assertEqual((self.work / "one.txt").read_text(encoding="utf-8"), "旧一")
        self.assertFalse((self.work / "two.txt").exists())

    def test_large_file_skipped_and_reported(self):
        target = self.work / "big.txt"
        target.write_bytes(b"x" * (checkpoints.MAX_FILE_BYTES + 10))
        record = checkpoints.snapshot(target, "big.txt", "fs_write", owner="game:test", base=self.work)
        self.assertIn("2 MB", record["skipped"])
        result = checkpoints.undo("big.txt", owner="game:test")
        self.assertEqual(result["undone"], [])
        self.assertTrue(result["skipped"])

    def test_edit_file_checkpoint(self):
        target = self.work / "b.py"
        target.write_text("a = 1\n", encoding="utf-8")
        workspace_files.edit_file("b.py", "1", "2", owner="game:test", tool="fs_edit")
        self.assertEqual(target.read_text(encoding="utf-8"), "a = 2\n")
        checkpoints.undo("b.py", owner="game:test")
        self.assertEqual(target.read_text(encoding="utf-8"), "a = 1\n")

    def test_recent_and_detail(self):
        self.write("c.txt", "新内容")
        listing = checkpoints.recent()
        self.assertEqual(listing["items"][0]["path"], "c.txt")
        self.assertEqual(listing["items"][0]["tool"], "fs_write")
        entry = listing["items"][0]
        detail = checkpoints.detail("c.txt", run_id=entry["run_id"], entry_id=entry["entry_id"])
        self.assertFalse(detail["existed"])
        self.assertEqual(detail["after"], "新内容")

    def test_owner_isolation(self):
        self.write("mine.txt", "我的", owner="game:mine")
        self.write("yours.txt", "你的", owner="game:yours")
        self.assertEqual(checkpoints.recent(owner="game:mine")["items"][0]["path"], "mine.txt")
        self.assertEqual(len(checkpoints.recent()["items"]), 2)

    def test_prune_keeps_pinned_and_new(self):
        self.write("old.txt", "旧")
        runs = checkpoints._owner_runs("game:test")
        self.assertTrue(runs)
        run_dir = Path(runs[0]["dir"])
        # 把这段快照挪到 30 天前的日期目录，模拟过期
        old_day = run_dir.parent.parent / "20000101"
        old_day.mkdir(parents=True, exist_ok=True)
        moved = old_day / run_dir.name
        run_dir.rename(moved)
        checkpoints.prune()
        self.assertFalse(moved.exists())
        self.write("keep.txt", "新")
        checkpoints.pin("game:test", checkpoints._owner_runs("game:test")[0]["run_id"])
        checkpoints.prune()
        self.assertTrue(checkpoints._owner_runs("game:test"))


class UndoToolTests(unittest.TestCase):
    def test_tool_declared(self):
        from core.persona_runtime import fixed_tool_specs

        names = [item["function"]["name"] for item in fixed_tool_specs()]
        self.assertIn("fs_undo", names)

    def test_root_lives_under_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(ability_packs, "_library_dir", lambda: tmp):
                self.assertEqual(checkpoints.root(), Path(tmp).resolve() / "checkpoints")


if __name__ == "__main__":
    unittest.main()
