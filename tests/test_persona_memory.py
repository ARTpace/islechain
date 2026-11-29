import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main
ability_packs = import_module("routers.ability_packs")


class PersonaDeskAndMemoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_desk(self, persona_id, text, updated_at=0):
        path = ability_packs._desk_path(persona_id, self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        main.atomic_write_json(path, {"text": text, "revision": "r1", "updated_at": updated_at}, ensure_ascii=False)

    def test_desk_context_carries_note_and_file_names(self):
        self.write_desk("custom:desk", "用户偏好：先看结论", updated_at=1700000000)
        files = ability_packs.desk_files("custom:desk", self.root)
        files.mkdir(parents=True)
        (files / "brief.md").write_text("交付要附截图", encoding="utf-8")
        (files / "blob.bin").write_bytes(b"x" * 1024)
        context = ability_packs.desk_context("custom:desk", self.root)
        self.assertIn("先看结论", context)
        self.assertIn("brief.md", context)
        self.assertIn("blob.bin", context)
        self.assertIn("最后更新", context)
        previews = ability_packs.desk_file_previews("custom:desk", self.root)
        self.assertEqual([item["text"] for item in previews], ["交付要附截图"])

    def test_empty_desk_adds_no_section(self):
        self.assertEqual(ability_packs.desk_context("custom:empty", self.root), "")

    def test_append_note_keeps_user_text_and_forbids_empty(self):
        self.write_desk("custom:append", "用户写的正文")
        saved = ability_packs.append_desk_note("custom:append", "记住：\n周三交稿", self.root)
        self.assertIn("角色", saved["text"])
        self.assertIn("周三交稿", saved["text"])
        snapshot = ability_packs.desk_snapshot("custom:append", self.root)
        self.assertTrue(snapshot["text"].startswith("用户写的正文"))
        self.assertTrue(snapshot["revision"] != "r1")
        with self.assertRaises(ValueError):
            ability_packs.append_desk_note("custom:append", "   ", self.root)

    def test_memory_candidates_take_json_array_only(self):
        raw = '好的，这是结果：\n```json\n[{"text": "用户喜欢先看结论"}, {"text": "x"}]\n```'
        self.assertEqual(ability_packs.memory_candidates(raw), ["用户喜欢先看结论"])
        self.assertEqual(ability_packs.memory_candidates("没有 JSON"), [])

    def test_memory_duplicate_rules(self):
        entries = {"a": {"text": "用户喜欢先看结论"}}
        self.assertTrue(ability_packs.memory_is_duplicate("用户喜欢先看结论。", entries))
        self.assertFalse(ability_packs.memory_is_duplicate("交付要附截图", entries))

    async def test_summarize_only_writes_new_sentences(self):
        persona = {"id": "custom:mem"}
        path = ability_packs.memory_path(persona["id"], self.root)
        path.parent.mkdir(parents=True)
        main.atomic_write_json(
            path, {"a": {"text": "用户喜欢先看结论", "enabled": True, "pinned": False}}, ensure_ascii=False)
        records = [{"messages": [
            {"role": "user", "content": "以后都先给我结论"},
            {"role": "assistant", "content": "好"},
        ]}]
        reply = {"text": json.dumps([{"text": "用户喜欢先看结论"}, {"text": "交付要附截图"}], ensure_ascii=False)}
        with patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model:
            result = await ability_packs.summarize_persona_memory(persona, records, account=self.root)
        model.assert_awaited_once()
        self.assertEqual(result["added"], ["交付要附截图"])
        self.assertEqual(result["skipped"], 1)
        entries = ability_packs.read_memories(path)
        auto = [item for item in entries.values() if item.get("source") == "role"]
        self.assertEqual([item["text"] for item in auto], ["交付要附截图"])

    async def test_auto_summary_respects_flag_and_daily_interval(self):
        # accounts/ 只作为「会话来源」遍历；记忆统一落在 ability-library/
        account = self.root / "accounts" / "owner"
        account.mkdir(parents=True, exist_ok=True)
        library_root = self.root / "ability-library"
        conversations = self.root / "conversations"
        people = [{"id": "custom:auto", "memory_auto": True}, {"id": "custom:off", "memory_auto": False}]
        reply = {"text": json.dumps([{"text": "用户要先看结论"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(conversations)),
              patch.object(ability_packs, "personas", return_value=people),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model):
            record = main.new_conversation("owner", "自动记")
            record["persona_id"] = "custom:auto"
            record["messages"] = [
                {"role": "user", "content": "以后先给结论"},
                {"role": "assistant", "content": "好"},
            ]
            main.save_conversation("owner", record)
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9), 1)
            model.assert_awaited_once()
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9 + 60), 0)
            model.assert_awaited_once()
        entries = ability_packs.read_memories(ability_packs.memory_path("custom:auto", library_root))
        self.assertEqual([item["text"] for item in entries.values()], ["用户要先看结论"])
        self.assertEqual(ability_packs.read_memories(ability_packs.memory_path("custom:off", library_root)), {})

    async def test_summarize_endpoint_turns_recent_chat_into_memory(self):
        from fastapi import FastAPI
        import httpx

        app = FastAPI()
        app.include_router(ability_packs.router)
        persona = {"id": "custom:http"}
        reply = {"text": json.dumps([{"text": "用户先要结论"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(self.root / "conversations")),
              patch.object(main, "USER_DATA_DIR", str(self.root)),
              patch.object(ability_packs, "_username", return_value="owner"),
              patch.object(ability_packs, "read_persona", return_value=persona),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply)):
            record = main.new_conversation("owner", "试聊")
            record["persona_id"] = persona["id"]
            record["messages"] = [
                {"role": "user", "content": "以后先给结论"},
                {"role": "assistant", "content": "好"},
            ]
            main.save_conversation("owner", record)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/packs/personas/custom:http/memory/summarize", json={"limit": 3})
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data["added"], ["用户先要结论"])
                self.assertEqual([item["source"] for item in data["memories"]], ["role"])
                empty = await client.post("/api/packs/personas/custom:http/memory/summarize", json={"limit": 3})
                self.assertEqual(empty.json()["added"], [])

    def test_schedule_material_carries_task_results(self):
        library_root = self.root / "ability-library"
        folder = library_root / "schedules"
        folder.mkdir(parents=True)
        (folder / "a.json").write_text(json.dumps({
            "persona_id": "custom:job", "task": "每早看竞品",
            "history": [{"at": 1, "status": "done", "result": "竞品A降价 10%"}],
        }, ensure_ascii=False), encoding="utf-8")
        text = ability_packs.schedule_material("custom:job", library_root)
        self.assertIn("每早看竞品", text)
        self.assertIn("竞品A降价", text)
        self.assertEqual(ability_packs.schedule_material("custom:other", library_root), "")

    async def test_auto_summary_runs_by_default_and_reads_schedule_results(self):
        library_root = self.root / "ability-library"
        folder = library_root / "schedules"
        folder.mkdir(parents=True)
        (self.root / "accounts" / "owner").mkdir(parents=True, exist_ok=True)
        (folder / "a.json").write_text(json.dumps({
            "persona_id": "custom:job", "task": "每早看竞品",
            "history": [{"at": 1, "status": "done", "result": "竞品A降价 10%"}],
        }, ensure_ascii=False), encoding="utf-8")
        reply = {"text": json.dumps([{"text": "竞品A在降价"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(self.root / "conversations")),
              patch.object(ability_packs, "personas", return_value=[{"id": "custom:job"}]),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model):
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9), 1)
            model.assert_awaited_once()
        entries = ability_packs.read_memories(ability_packs.memory_path("custom:job", library_root))
        self.assertEqual([item["text"] for item in entries.values()], ["竞品A在降价"])
