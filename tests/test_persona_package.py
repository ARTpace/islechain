"""角色包：一个角色一个目录，卡片、头像、记忆、快照都在里面。"""
import json
import tempfile
import unittest
import zipfile
from importlib import import_module
from pathlib import Path

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

persona_package = import_module("core.persona_package")
ability_packs = import_module("routers.ability_packs")


class PersonaPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "thumbnails" / "avatars").mkdir(parents=True)
        (self.root / "thumbnails" / "avatars" / "demo.png").write_bytes(b"png-bytes")
        self.persona = {"id": "custom:demo", "name": "演示", "prompt": "你是演示",
                        "avatar": "/api/packs/persona-avatars/demo.png"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_sync_writes_card_and_avatar(self):
        folder = persona_package.sync_persona(self.persona, self.root)
        self.assertTrue((folder / "card.json").is_file())
        self.assertEqual((folder / "avatar.png").read_bytes(), b"png-bytes")
        card = json.loads((folder / "card.json").read_text(encoding="utf-8"))
        self.assertEqual(card["name"], "演示")

    def test_memory_lives_in_same_folder(self):
        path = ability_packs.memory_path("custom:demo", self.root)
        ability_packs.add_role_memory("custom:demo", "用户偏好冷色调。", account=self.root)
        self.assertTrue((path.parent / "memory" / "facts.md").is_file())
        folder = persona_package.sync_persona(self.persona, self.root)
        self.assertEqual(folder.name, "yan-shi")
        self.assertEqual(ability_packs.memory_path("custom:demo", self.root).parent, folder)
        self.assertTrue((folder / "memory" / "facts.md").is_file())
        self.assertFalse(path.parent.exists())

    def test_export_zip_contains_everything(self):
        ability_packs.add_role_memory("custom:demo", "用户偏好冷色调。", account=self.root)
        target = persona_package.export_zip(self.persona, self.root,
                                            destination=Path(self.tmp.name) / "bundle.zip")
        names = set(zipfile.ZipFile(target).namelist())
        self.assertIn("card.json", names)
        self.assertIn("avatar.png", names)
        self.assertIn("memory/facts.md", names)

    def test_export_zip_without_persona_dir(self):
        with self.assertRaises(ValueError):
            persona_package.export_zip({"id": ""}, self.root)

    def test_slug_is_readable(self):
        self.assertEqual(persona_package.slugify("顾临"), "gu-lin")
        self.assertEqual(persona_package.slugify("Anima Prime"), "anima-prime")
        self.assertEqual(persona_package.slugify("郑宇希"), "zheng-yu-xi")
        self.assertEqual(persona_package.slugify("  "), "persona")

    def test_rename_moves_folder(self):
        first = persona_package.sync_persona(self.persona, self.root)
        self.assertEqual(first.name, "yan-shi")
        (first / "memory").mkdir()
        (first / "memory" / "facts.md").write_text("# 角色记忆\n", encoding="utf-8")
        renamed = persona_package.sync_persona({**self.persona, "name": "演示二"}, self.root)
        self.assertEqual(renamed.name, "yan-shi-er")
        self.assertTrue((renamed / "memory" / "facts.md").is_file())
        self.assertFalse(first.exists())
        index = persona_package.read_index(self.root)
        self.assertEqual(index["custom:demo"], "yan-shi-er")

    def test_same_name_gets_short_hash(self):
        persona_package.sync_persona({"id": "custom:a", "name": "同名"}, self.root)
        other = persona_package.sync_persona({"id": "custom:b", "name": "同名"}, self.root)
        self.assertNotEqual(other.name, "tong-ming")
        self.assertTrue(other.name.startswith("tong-ming-"))
