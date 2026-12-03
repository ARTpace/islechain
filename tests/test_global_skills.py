import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core.persona_runtime import build_context, merge_bindings

ability_packs = import_module("routers.ability_packs")

CATALOG = {
    "doc-style": {"name": "doc-style", "displayName": "文档规范", "description": "写文档的规矩",
                  "body": "文档正文", "slot": "", "category": "写作", "requires_packs": []},
    "img-style": {"name": "img-style", "displayName": "出图规范", "description": "出图的规矩",
                  "body": "出图正文", "slot": "", "category": "图像", "requires_packs": []},
    "pin-only": {"name": "pin-only", "displayName": "常驻规范", "description": "常驻",
                 "body": "常驻正文", "slot": "", "category": "写作", "requires_packs": []},
}


class MergeBindingTests(unittest.TestCase):
    def test_global_rides_along_and_persona_can_disable(self):
        merged = merge_bindings([{"skill": "doc-style", "mode": "pin", "enabled": False}],
                                [{"skill": "doc-style", "mode": "pin"}, {"skill": "img-style", "mode": "auto"}])
        names = [rule["skill"] for rule in merged]
        self.assertNotIn("doc-style", names)      # 角色关掉就真关掉
        self.assertIn("img-style", names)

    def test_enforced_global_cannot_be_disabled(self):
        merged = merge_bindings([{"skill": "doc-style", "mode": "pin", "enabled": False}],
                                [{"skill": "doc-style", "mode": "pin", "enforced": True}])
        self.assertEqual([rule["skill"] for rule in merged], ["doc-style"])

    def test_persona_mode_wins_for_same_skill(self):
        merged = merge_bindings([{"skill": "doc-style", "mode": "keyword", "keywords": ["文档"]}],
                                [{"skill": "doc-style", "mode": "auto"}])
        self.assertEqual(merged[0]["mode"], "keyword")
        self.assertEqual(len([r for r in merged if r["skill"] == "doc-style"]), 1)

    def test_global_pin_lands_in_context(self):
        built = build_context({"name": "顾临", "skill_bindings": []}, CATALOG, "写个说明",
                              global_bindings=[{"skill": "pin-only", "mode": "pin"}])
        joined = "\n".join(built["sections"])
        self.assertIn("全局常驻技能 pin-only", joined)
        self.assertIn("常驻正文", joined)
        self.assertIn("pin-only", built["equipped"])

    def test_global_auto_only_injects_name(self):
        built = build_context({"name": "顾临", "skill_bindings": []}, CATALOG, "写个说明",
                              global_bindings=[{"skill": "img-style", "mode": "auto"}])
        joined = "\n".join(built["sections"])
        self.assertIn("- img-style：出图的规矩", joined)
        self.assertNotIn("出图正文", joined)

    def test_global_keyword_needs_match(self):
        rules = [{"skill": "doc-style", "mode": "keyword", "keywords": ["文档"]}]
        hit = build_context({}, CATALOG, "整理这份文档", global_bindings=rules)
        miss = build_context({}, CATALOG, "画张图", global_bindings=rules)
        self.assertIn("全局技能 doc-style", "\n".join(hit["sections"]))
        self.assertNotIn("全局技能 doc-style", "\n".join(miss["sections"]))

    def test_duplicate_global_rules_inject_once(self):
        rules = [{"skill": "pin-only", "mode": "pin"}] * 3
        built = build_context({}, CATALOG, "", global_bindings=rules)
        joined = "\n".join(built["sections"])
        self.assertEqual(joined.count("常驻正文"), 1)
        self.assertEqual(built["equipped"].count("pin-only"), 1)

    def test_persona_owned_skill_is_not_labelled_global(self):
        built = build_context({"skill_bindings": [{"skill": "pin-only", "mode": "pin"}]}, CATALOG, "",
                              global_bindings=[{"skill": "pin-only", "mode": "auto"}])
        joined = "\n".join(built["sections"])
        self.assertIn("常驻技能 pin-only", joined)
        self.assertNotIn("全局常驻技能", joined)

    def test_global_skill_does_not_narrow_tool_allowlist(self):
        catalog = {**CATALOG, "narrow": {"name": "narrow", "displayName": "窄口", "description": "x",
                                         "body": "b", "slot": "", "allowed_tools": ["only_this"]}}
        built = build_context({}, catalog, "", global_bindings=[{"skill": "narrow", "mode": "pin"}])
        self.assertEqual(built["equipped"], ["narrow"])
        self.assertEqual(built["persona_equipped"], [])

    def test_persona_skill_still_narrows_tool_allowlist(self):
        catalog = {**CATALOG, "narrow": {"name": "narrow", "displayName": "窄口", "description": "x",
                                         "body": "b", "slot": "", "allowed_tools": ["only_this"]}}
        built = build_context({"skill_bindings": [{"skill": "narrow", "mode": "pin"}]}, catalog, "")
        self.assertEqual(built["persona_equipped"], ["narrow"])


class GlobalSkillStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name)
        self.patches = [patch.object(ability_packs, "_library_dir", lambda: self.lib)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_missing_file_means_empty(self):
        self.assertEqual(ability_packs.read_global_skills(), [])

    def test_broken_file_does_not_raise(self):
        (self.lib / "global_skills.json").write_text("{oops", encoding="utf-8")
        self.assertEqual(ability_packs.read_global_skills(), [])

    def test_roundtrip_and_sanitize(self):
        ability_packs.write_global_skills([
            {"skill": "doc-style", "mode": "wild", "keywords": [" 文档 ", ""], "enforced": 1},
            {"skill": "", "mode": "auto"},
        ])
        rules = ability_packs.read_global_skills()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["mode"], "auto")      # 非法模式回落
        self.assertEqual(rules[0]["keywords"], ["文档"])


class TrialContextGlobalTests(unittest.TestCase):
    def test_global_pin_reaches_trial_context(self):
        empty = {name: {"text": ""} for name in ("global", "pinned", "profile", "work", "timeline")}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ability_packs, "_library_dir", lambda: Path(tmp)), \
                patch.object(ability_packs, "_skill_catalog_for_ratio", lambda: dict(CATALOG)), \
                patch.object(ability_packs, "read_workspace_settings", lambda: {"workdir": ""}), \
                patch.object(ability_packs, "assemble_persona_memory", lambda *a, **k: {"sections": empty}), \
                patch.object(ability_packs, "desk_context", lambda *a, **k: ""):
            ability_packs.write_global_skills([{"skill": "pin-only", "mode": "pin"}])
            sections = ability_packs.trial_context({"id": "p1", "name": "顾临", "skill_bindings": []}, "随便聊聊")
        self.assertIn("全局常驻技能 pin-only", "\n\n".join(sections))


class PinBudgetTests(unittest.TestCase):
    def test_oversized_pin_is_skipped_whole(self):
        body = "长" * 4500
        catalog = {
            "big-a": {"name": "big-a", "displayName": "大块A", "description": "x", "body": body,
                      "slot": "", "requires_packs": []},
            "big-b": {"name": "big-b", "displayName": "大块B", "description": "x",
                      "body": "短" + body, "slot": "", "requires_packs": []},
        }
        built = build_context({}, catalog, "",
                              global_bindings=[{"skill": "big-a", "mode": "pin"},
                                               {"skill": "big-b", "mode": "pin"}])
        joined = "\n".join(built["sections"])
        self.assertEqual(built["skipped_pins"], ["big-b"])       # 第二块装不下就整条跳过
        self.assertIn(body, joined)                               # 第一块完整
        self.assertNotIn("短" + body[:100], joined)               # 跳过的不留半截
        self.assertIn("常驻技能超出预算没装进去：big-b", joined)
        self.assertLessEqual(built["pin_chars"], 8000)


class GlobalSkillCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name)
        self.patches = [patch.object(ability_packs, "_library_dir", lambda: self.lib)]
        for item in self.patches:
            item.start()
        ability_packs.invalidate_global_skills_cache()

    def tearDown(self):
        ability_packs.invalidate_global_skills_cache()
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_write_invalidates_cache(self):
        ability_packs.write_global_skills([{"skill": "doc-style", "mode": "auto"}])
        self.assertEqual([r["mode"] for r in ability_packs.read_global_skills()], ["auto"])
        ability_packs.write_global_skills([{"skill": "doc-style", "mode": "pin"}])
        self.assertEqual([r["mode"] for r in ability_packs.read_global_skills()], ["pin"])

    def test_returned_rules_are_copies(self):
        ability_packs.write_global_skills([{"skill": "doc-style", "mode": "auto"}])
        rules = ability_packs.read_global_skills()
        rules[0]["mode"] = "pin"
        self.assertEqual(ability_packs.read_global_skills()[0]["mode"], "auto")

    def test_external_edit_is_picked_up(self):
        ability_packs.write_global_skills([{"skill": "doc-style", "mode": "auto"}])
        ability_packs.read_global_skills()
        path = ability_packs.global_skills_path()
        path.write_text(json.dumps({"skills": [{"skill": "img-style", "mode": "pin"}]}), encoding="utf-8")
        self.assertEqual([r["skill"] for r in ability_packs.read_global_skills()], ["img-style"])


class PlainChatGlobalTests(unittest.TestCase):
    """没有角色的普通对话也得带全局技能，否则「全局」只等于「所有角色」。"""

    def test_plain_chat_gets_global_sections(self):
        chat_mod = import_module("routers.chat")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ability_packs, "_library_dir", lambda: Path(tmp)), \
                patch.object(ability_packs, "_skill_catalog_for_ratio", lambda: dict(CATALOG)):
            ability_packs.invalidate_global_skills_cache()
            self.assertIsNone(chat_mod.global_skill_sections("随便聊聊"))
            ability_packs.write_global_skills([{"skill": "pin-only", "mode": "pin"}])
            sections = chat_mod.global_skill_sections("随便聊聊")
        self.assertTrue(any("全局常驻技能 pin-only" in part for part in sections))

    def test_plain_stream_prompt_carries_global_skill(self):
        """端到端：无角色会话发给模型的第一条 system 里必须有全局常驻正文。"""
        import asyncio

        import httpx
        from fastapi import FastAPI

        from core import agent_runtime
        from routers.chat import router as chat_router

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = Path(tmp.name) / 'library'
        lib.mkdir()
        seen = []

        def respond(request):
            seen.append(json.loads(request.content))
            delta = {'content': '收到'}
            return httpx.Response(200, text=f'data: {json.dumps({"choices": [{"delta": delta}]})}\n\ndata: [DONE]\n\n')

        client_type = httpx.AsyncClient
        with patch.object(main, 'USER_DATA_DIR', tmp.name), \
                patch.object(main, 'CONVERSATION_DIR', tmp.name), \
                patch.object(main, 'load_users', lambda: {'alice': {'token': 'local'}}), \
                patch.object(main, 'get_api_provider', lambda _: None), \
                patch.object(main, 'resolve_chat_provider', lambda *_: ('https://model.example', {}, 'test')), \
                patch.object(ability_packs, '_library_dir', lambda: lib), \
                patch.object(ability_packs, '_skill_catalog_for_ratio', lambda: dict(CATALOG)), \
                patch.object(agent_runtime.httpx, 'AsyncClient',
                             lambda **options: client_type(transport=httpx.MockTransport(respond), **options)):
            ability_packs.invalidate_global_skills_cache()
            ability_packs.write_global_skills([{"skill": "pin-only", "mode": "pin"}])
            app = FastAPI()
            app.add_middleware(main.RequestTokenMiddleware)
            app.include_router(chat_router)
            origin = 'http://127.0.0.1:7000'

            async def scenario():
                async with client_type(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
                    response = await client.post('/api/chat/stream',
                                                 headers={'origin': origin, 'authorization': 'Bearer local'},
                                                 json={'message': '随便聊聊', 'tool_mode': 'execute'})
                    self.assertEqual(response.status_code, 200, response.text)

            asyncio.run(scenario())
        self.assertTrue(seen, '没有发出模型请求')
        system = seen[0]['messages'][0]
        self.assertEqual(system['role'], 'system')
        self.assertIn("全局常驻技能 pin-only", system['content'])
        self.assertIn("常驻正文", system['content'])


class GlobalSkillApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name)
        self.patches = [patch.object(ability_packs, "_library_dir", lambda: self.lib),
                        patch.object(ability_packs, "_skill_catalog_for_ratio", lambda: dict(CATALOG)),
                        patch.object(main, "load_users", lambda: {"alice": {"token": "local"}})]
        for item in self.patches:
            item.start()
        app = FastAPI()
        app.include_router(ability_packs.router)
        self.client = TestClient(app, base_url="http://127.0.0.1:7000",
                                 headers={"origin": "http://127.0.0.1:7000",
                                          "authorization": "Bearer local"})

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def test_put_then_get_and_rejects_unknown(self):
        response = self.client.put("/api/packs/skills/global", json={
            "skills": [{"skill": "doc-style", "mode": "pin", "enabled": True, "keywords": []}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["count"], 1)
        listing = self.client.get("/api/packs/skills/global").json()
        self.assertEqual([item["skill"] for item in listing["items"]], ["doc-style"])
        self.assertEqual(listing["items"][0]["name"], "文档规范")
        self.assertIn("doc-style", [item["name"] for item in listing["catalog"]])
        saved = json.loads((self.lib / "global_skills.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["skills"][0]["mode"], "pin")

        rejected = self.client.put("/api/packs/skills/global", json={
            "skills": [{"skill": "no-such-skill", "mode": "pin"}]})
        self.assertEqual(rejected.status_code, 422)


if __name__ == "__main__":
    unittest.main()
