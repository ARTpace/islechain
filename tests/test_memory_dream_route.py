"""整理记忆的接口：跑一次、看快照、撤销。"""
import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

ability_packs = import_module("routers.ability_packs")
dream = import_module("core.persona_memory_dream")


class MemoryDreamRouteTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        async def read_persona(*_args, **_kwargs):
            return {"id": "custom:route", "name": "路由", "preferred_chat_model": {}}

        self.patches = [patch.object(ability_packs, "read_persona", read_persona),
                        patch.object(main, "ability_library_dir", lambda: str(self.root)),
                        patch.object(ability_packs, "_refresh_persona_timeline", lambda *_: None),
                        patch.object(main, "load_users", lambda: {"alice": {"token": "local"}})]
        for item in self.patches:
            item.start()
        self.first = ability_packs.add_role_memory("custom:route", "用户叫宇良。")["saved"]
        self.second = ability_packs.add_role_memory("custom:route", "用户现用名：煜亮。")["saved"]
        self.third = ability_packs.add_role_memory("custom:route", "用户偏好冷色调。")["saved"]
        plan = {"groups": [{"ids": [self.first["id"], self.second["id"]], "relation": "same_meaning",
                            "text": "用户现用名煜亮。", "keep": self.second["id"]},
                           {"ids": [self.third["id"]], "relation": "distinct"}], "forget": []}

        def fake_caller(_persona, provider="", model=""):
            async def call(system_prompt, payload):
                if system_prompt is dream.VERIFY_PROMPT:
                    return json.dumps({"ok": True, "issues": []})
                return json.dumps(plan, ensure_ascii=False)
            return call

        self.patches.append(patch.object(ability_packs, "_dream_caller", fake_caller))
        self.patches[-1].start()
        app = FastAPI()
        app.include_router(ability_packs.router)
        self.client = TestClient(app, base_url="http://127.0.0.1:7000",
                                 headers={"origin": "http://127.0.0.1:7000",
                                          "authorization": "Bearer local"})

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_run_list_and_restore(self):
        path = "/api/packs/personas/custom:route/memory/dream"
        run = self.client.post(path)
        self.assertEqual(run.status_code, 200, run.text)
        body = run.json()
        self.assertEqual(body["merged"], 1)
        self.assertTrue(body["revision"])

        state = self.client.get(path).json()
        self.assertEqual(state["state"]["lastRun"]["merged"], 1)
        self.assertTrue(state["revisions"])

        store = ability_packs.memory_path("custom:route")
        self.assertNotIn(self.first["id"], ability_packs.read_persona_facts(store))

        restored = self.client.post(path + "/restore", json={})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIn(self.first["id"], ability_packs.read_persona_facts(store))
