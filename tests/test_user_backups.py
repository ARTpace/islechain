import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import user_backups


def archive_bytes(entries: dict[str, bytes], *, manifest: dict | None = None, extra=None) -> bytes:
    stream = io.BytesIO()
    metadata = manifest if manifest is not None else {
        "application": "islechain",
        "schemaVersion": 1,
        "createdAt": "2026-11-29T00:00:00+00:00",
        "entries": {name: {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                    for name, content in entries.items()},
    }
    with zipfile.ZipFile(stream, "w") as archive:
        for name, content in entries.items():
            archive.writestr("islechain-data/" + name, content)
        archive.writestr("islechain-data/manifest.json", json.dumps(metadata))
        for info, content in extra or []:
            archive.writestr(info, content)
    return stream.getvalue()


class UserBackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def put_archive(self, raw: bytes, home: Path | None = None, name="probe.zip"):
        target_home = home or self.home
        directory = target_home / "backups"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(raw)
        return name

    def test_backup_roundtrip_and_exclusions(self):
        (self.home / "global_config.json").write_text('{"theme":"dark"}', encoding="utf-8")
        (self.home / "api.env").write_text("SECRET=test-only", encoding="utf-8")
        (self.home / "output").mkdir()
        (self.home / "output" / "image.txt").write_bytes(b"image")
        (self.home / "cache").mkdir()
        (self.home / "cache" / "rebuild.txt").write_text("cache", encoding="utf-8")
        (self.home / "logs" / "migrations").mkdir(parents=True)
        (self.home / "logs" / "migrations" / "probe.json").write_text("{}", encoding="utf-8")
        (self.home / "logs" / "app.log").write_text("private log", encoding="utf-8")
        run_root = self.home / "agent-runs" / "owner" / "run"
        run_root.mkdir(parents=True)
        (run_root / "run.json").write_text('{"status":"completed"}', encoding="utf-8")
        (run_root / "manifest.json").write_text('{"runId":"run"}', encoding="utf-8")
        link = self.home / "linked"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError:
            pass

        created = user_backups.create_backup(self.home)
        self.assertTrue(created["valid"])
        self.assertTrue(created["containsSecrets"])
        self.assertEqual(created["fileCount"], 6)
        self.assertIn("cache", created["excluded"])
        self.assertIn("logs/app.log", created["excluded"])
        listed = user_backups.list_backups(self.home)
        self.assertEqual([item["name"] for item in listed], [created["name"]])

        restored_home = self.root / "restored"
        restored_home.mkdir()
        (restored_home / "backups").mkdir()
        shutil.copy2(self.home / "backups" / created["name"], restored_home / "backups" / created["name"])
        plan = user_backups.plan_restore(created["name"], restored_home)
        self.assertEqual(plan["counts"]["new"], 6)
        result = user_backups.restore_backup(created["name"], restored_home)
        self.assertEqual(result["restored"], 6)
        self.assertEqual((restored_home / "output" / "image.txt").read_bytes(), b"image")
        self.assertEqual((restored_home / "agent-runs" / "owner" / "run" / "run.json").read_text(encoding="utf-8"), '{"status":"completed"}')
        self.assertFalse((restored_home / "cache").exists())
        self.assertFalse((restored_home / "linked").exists())
        again = user_backups.restore_backup(created["name"], restored_home)
        self.assertEqual(again["unchanged"], 6)

    def test_merge_preserves_conflicts_and_adds_missing(self):
        (self.home / "config.json").write_text("old", encoding="utf-8")
        (self.home / "nested").mkdir()
        (self.home / "nested" / "new.txt").write_text("new", encoding="utf-8")
        backup = user_backups.create_backup(self.home)
        (self.home / "config.json").write_text("user", encoding="utf-8")
        (self.home / "nested" / "new.txt").unlink()
        plan = user_backups.plan_restore(backup["name"], self.home)
        self.assertEqual(plan["counts"]["conflict"], 1)
        self.assertEqual(plan["counts"]["new"], 1)
        result = user_backups.restore_backup(backup["name"], self.home)
        self.assertEqual(result["restored"], 1)
        self.assertEqual(result["conflict"], 1)
        self.assertEqual((self.home / "config.json").read_text(encoding="utf-8"), "user")
        self.assertEqual((self.home / "nested" / "new.txt").read_text(encoding="utf-8"), "new")

    def test_rejects_traversal_duplicate_symlink_and_hash_mismatch(self):
        cases = [
            archive_bytes({"../escape": b"x"}),
            archive_bytes({"folder/file": b"x"}, extra=[("islechain-data/FOLDER/file", b"y")]),
            archive_bytes({"file": b"x"}, manifest={"application": "islechain", "schemaVersion": 1,
                "entries": {"file": {"bytes": 1, "sha256": "0" * 64}}}),
        ]
        symlink_stream = io.BytesIO()
        with zipfile.ZipFile(symlink_stream, "w") as archive:
            info = zipfile.ZipInfo("islechain-data/link")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "target")
            archive.writestr("islechain-data/manifest.json", json.dumps({
                "application": "islechain", "schemaVersion": 1,
                "entries": {"link": {"bytes": 6, "sha256": hashlib.sha256(b"target").hexdigest()}},
            }))
        cases.append(symlink_stream.getvalue())
        for raw in cases:
            with self.subTest(raw=raw[:20]):
                name = self.put_archive(raw)
                with self.assertRaises(user_backups.UnsafeBackup):
                    user_backups.inspect_backup(name, self.home)
                with self.assertRaises(user_backups.UnsafeBackup):
                    user_backups.restore_backup(name, self.home)
        self.assertFalse((self.root / "escape").exists())

    def test_validation_finishes_before_any_restore_write(self):
        raw = archive_bytes({"good.txt": b"good", "bad.txt": b"bad"}, manifest={
            "application": "islechain", "schemaVersion": 1,
            "entries": {
                "good.txt": {"bytes": 4, "sha256": hashlib.sha256(b"good").hexdigest()},
                "bad.txt": {"bytes": 3, "sha256": "0" * 64},
            },
        })
        name = self.put_archive(raw)
        with self.assertRaises(user_backups.UnsafeBackup):
            user_backups.restore_backup(name, self.home)
        self.assertFalse((self.home / "good.txt").exists())
        self.assertFalse((self.home / "bad.txt").exists())

    def test_restore_failure_rolls_back_created_files(self):
        (self.home / "one.txt").write_text("one", encoding="utf-8")
        (self.home / "two.txt").write_text("two", encoding="utf-8")
        backup = user_backups.create_backup(self.home)
        (self.home / "one.txt").unlink()
        (self.home / "two.txt").unlink()
        real_link = os.link

        def fail_second_file(source, destination):
            if Path(destination) == self.home / "two.txt":
                raise OSError("injected install failure")
            return real_link(source, destination)

        with patch.object(user_backups.os, "link", side_effect=fail_second_file):
            with self.assertRaises(OSError):
                user_backups.restore_backup(backup["name"], self.home)
        self.assertFalse((self.home / "one.txt").exists())
        self.assertFalse((self.home / "two.txt").exists())
        self.assertFalse(list(self.home.glob(".*.restore-*")))

    def test_rollback_preserves_concurrent_modification(self):
        (self.home / "one.txt").write_text("one", encoding="utf-8")
        (self.home / "two.txt").write_text("two", encoding="utf-8")
        backup = user_backups.create_backup(self.home)
        (self.home / "one.txt").unlink()
        (self.home / "two.txt").unlink()
        real_link = os.link

        def modify_then_fail(source, destination):
            if Path(destination) == self.home / "two.txt":
                (self.home / "one.txt").write_text("concurrent", encoding="utf-8")
                raise OSError("injected install failure")
            return real_link(source, destination)

        with patch.object(user_backups.os, "link", side_effect=modify_then_fail):
            with self.assertRaises(OSError):
                user_backups.restore_backup(backup["name"], self.home)
        self.assertEqual((self.home / "one.txt").read_text(encoding="utf-8"), "concurrent")
        self.assertFalse((self.home / "two.txt").exists())

    def test_restore_installs_only_complete_files(self):
        (self.home / "complete.txt").write_text("complete", encoding="utf-8")
        backup = user_backups.create_backup(self.home)
        destination = self.home / "complete.txt"
        destination.unlink()
        real_fsync = os.fsync

        def check_not_visible(descriptor):
            self.assertFalse(destination.exists())
            return real_fsync(descriptor)

        with patch.object(user_backups.os, "fsync", side_effect=check_not_visible):
            result = user_backups.restore_backup(backup["name"], self.home)
        self.assertEqual(result["restored"], 1)
        self.assertEqual(destination.read_text(encoding="utf-8"), "complete")

    def test_concurrent_destination_is_never_overwritten(self):
        (self.home / "race.txt").write_text("stored", encoding="utf-8")
        backup = user_backups.create_backup(self.home)
        destination = self.home / "race.txt"
        destination.unlink()
        real_link = os.link

        def racing_link(source, destination):
            if Path(destination) == self.home / "race.txt":
                (self.home / "race.txt").write_text("other process", encoding="utf-8")
                raise FileExistsError(str(destination))
            return real_link(source, destination)

        with patch.object(user_backups.os, "link", side_effect=racing_link):
            result = user_backups.restore_backup(backup["name"], self.home)
        self.assertEqual(result["conflict"], 1)
        self.assertEqual(destination.read_text(encoding="utf-8"), "other process")

    def test_backup_directory_link_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        link = self.home / "backups"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("当前账户不能创建符号链接")
        with self.assertRaises(user_backups.BackupError):
            user_backups.create_backup(self.home)
        with self.assertRaises(user_backups.BackupError):
            user_backups.list_backups(self.home)
        self.assertFalse(any(outside.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows junction regression")
    def test_backup_directory_junction_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        link = self.home / "backups"
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True, text=True,
        )
        if result.returncode:
            self.skipTest("当前账户不能创建目录联接")
        try:
            with self.assertRaises(user_backups.BackupError):
                user_backups.create_backup(self.home)
            with self.assertRaises(user_backups.BackupError):
                user_backups.list_backups(self.home)
            self.assertFalse(any(outside.iterdir()))
        finally:
            os.rmdir(link)

    def test_backup_name_cannot_escape_directory(self):
        with self.assertRaises(user_backups.BackupError):
            user_backups.inspect_backup("../secret.zip", self.home)
        corrupt = self.put_archive(b"not a zip")
        listed = {item["name"]: item for item in user_backups.list_backups(self.home)}
        self.assertFalse(listed[corrupt]["valid"])


if __name__ == "__main__":
    unittest.main()
