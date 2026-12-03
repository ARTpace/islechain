"""模型写下的记忆 id 是 role-xxxxxxxx，面板得能改能删（以前被 uuid 路径参数卡成 422）。"""
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

ability_packs = import_module("routers.ability_packs")


class PersonaMemoryIdTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        async def read_persona(*_args, **_kwargs):
            return {"id": "custom:tool", "name": "工具人"}

        self.patches = [patch.object(ability_packs, "read_persona", read_persona),
                        patch.object(main, "ability_library_dir", lambda: str(self.root)),
                        patch.object(ability_packs, "_refresh_persona_timeline", lambda *_: None),
                        patch.object(main, "load_users", lambda: {"alice": {"token": "local"}})]
        for item in self.patches:
            item.start()
        self.saved = ability_packs.add_role_memory("custom:tool", "用户称呼是焕亮")["saved"]
        app = FastAPI()
        app.include_router(ability_packs.router)
        self.client = TestClient(app, base_url="http://127.0.0.1:7000",
                                 headers={"origin": "http://127.0.0.1:7000",
                                          "authorization": "Bearer local"})

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_role_prefix_id_can_be_edited_and_deleted(self):
        entry_id = self.saved["id"]
        path = f"/api/packs/personas/custom:tool/memory/{entry_id}"
        response = self.client.put(path, json={"text": "用户称呼是焕亮（改过）", "enabled": True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["text"], "用户称呼是焕亮（改过）")
        store = ability_packs.memory_path("custom:tool")
        entries = ability_packs.read_persona_facts(store)
        self.assertEqual(entries[entry_id]["text"], "用户称呼是焕亮（改过）")
        removed = self.client.delete(path)
        self.assertEqual(removed.status_code, 200, removed.text)
        entries = ability_packs.read_persona_facts(store)
        self.assertNotIn(entry_id, entries)

    def test_non_uuid_legacy_id_also_works(self):
        store = ability_packs.memory_path("custom:tool")
        entries = ability_packs.read_persona_facts(store)
        entries["test-01"] = {"id": "test-01", "text": "旧测试记忆", "enabled": True}
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(store) as data:
            data.update(entries)
        response = self.client.delete("/api/packs/personas/custom:tool/memory/test-01")
        self.assertEqual(response.status_code, 200, response.text)
        entries = ability_packs.read_persona_facts(store)
        self.assertNotIn("test-01", entries)

    def test_malformed_id_is_rejected(self):
        response = self.client.delete("/api/packs/personas/custom:tool/memory/bad%20id")
        self.assertEqual(response.status_code, 404, response.text)
