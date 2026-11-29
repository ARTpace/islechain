import json
import tempfile
import unittest
from pathlib import Path

from core import user_paths


class MigrationConflictTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def test_list_and_retry_after_user_resolves_conflict(self):
        source = self.home / "legacy-source.json"
        destination = self.home / "config.json"
        source.write_text("legacy", encoding="utf-8")
        destination.write_text("user", encoding="utf-8")
        self.assertEqual(user_paths.migrate_legacy_paths("probe", [(source, destination)], home=self.home), [])
        status = user_paths.migration_conflicts(home=self.home)
        self.assertEqual(status["total"], 1)
        row = status["modules"][0]
        self.assertEqual(row["conflictCount"], 1)
        self.assertTrue(row["canRetry"])
        self.assertEqual(row["conflicts"][0]["destinationType"], "file")
        destination.unlink()
        retried = user_paths.retry_migration("probe", self.home)
        self.assertEqual(retried["copied"], ["config.json"])
        self.assertEqual(retried["total"], 0)
        self.assertEqual(destination.read_text(encoding="utf-8"), "legacy")
        self.assertTrue(source.exists())

    def test_old_manifest_without_pairs_can_retry(self):
        source = self.home / "legacy-tree"
        source.mkdir()
        (source / "one.txt").write_text("one", encoding="utf-8")
        destination = self.home / "tree"
        destination.mkdir()
        (destination / "one.txt").write_text("user", encoding="utf-8")
        user_paths.migrate_legacy_paths("old", [(source, destination)], home=self.home)
        directory = self.home / "logs" / "migrations"
        for path in (directory / "old.json", directory / "old.state.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            data.pop("pairs", None)
            path.write_text(json.dumps(data), encoding="utf-8")
        (destination / "one.txt").unlink()
        result = user_paths.retry_migration("old", self.home)
        self.assertEqual(result["copied"], ["tree"])
        self.assertEqual((destination / "one.txt").read_text(encoding="utf-8"), "one")

    def test_tampered_destination_outside_home_is_rejected(self):
        source = self.home / "legacy.txt"
        source.write_text("legacy", encoding="utf-8")
        outside = self.root / "outside.txt"
        user_paths.migrate_legacy_paths("safe", [(source, self.home / "inside.txt")], home=self.home)
        state_path = self.home / "logs" / "migrations" / "safe.state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["pairs"] = [{"source": str(source), "destination": str(outside)}]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(ValueError):
            user_paths.retry_migration("safe", self.home)
        self.assertFalse(outside.exists())
    def test_tampered_source_outside_allowed_roots_is_rejected(self):
        source = self.home / "legacy.txt"
        destination = self.home / "inside.txt"
        source.write_text("legacy", encoding="utf-8")
        user_paths.migrate_legacy_paths("safe-source", [(source, destination)], home=self.home)
        outside = self.root / "secret.txt"
        outside.write_text("must not copy", encoding="utf-8")
        state_path = self.home / "logs" / "migrations" / "safe-source.state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["pairs"] = [{"source": str(outside), "destination": str(destination)}]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        manifest_path = self.home / "logs" / "migrations" / "safe-source.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["entries"][0]["source"] = str(outside)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        destination.unlink()
        status = user_paths.migration_conflicts("safe-source", self.home)
        self.assertEqual(status["total"], 0)
        self.assertEqual(status["modules"], [])
        with self.assertRaises(ValueError):
            user_paths.retry_migration("safe-source", self.home)
        self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
