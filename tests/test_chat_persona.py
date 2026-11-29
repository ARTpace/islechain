import json
import tempfile
import unittest
from contextlib import ExitStack
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI, HTTPException

import main
chat = import_module("routers.chat")
ability_packs = import_module("routers.ability_packs")
persona_visual = import_module("core.persona_visual")


def sse_events(text):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


class ResolvePersonaTests(unittest.TestCase):
    def test_bound_persona_wins_over_request(self):
        self.assertEqual(chat.resolve_persona_id(
            SimpleNamespace(persona_id=""), {"persona_id": "custom:one"}), "custom:one")

    def test_request_persona_binds_new_conversation(self):
        self.assertEqual(chat.resolve_persona_id(SimpleNamespace(persona_id="custom:one"), None), "custom:one")

    def test_no_persona_anywhere(self):
        self.assertEqual(chat.resolve_persona_id(SimpleNamespace(persona_id=""), {}), "")

    def test_switching_persona_on_existing_conversation_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            chat.resolve_persona_id(SimpleNamespace(persona_id="custom:two"), {"persona_id": "custom:one"})
        self.assertEqual(caught.exception.status_code, 409)


class PreferredModelTests(unittest.TestCase):
    """角色推荐模型不能顶掉用户选的模型，也不能把没配 Key 的渠道带进对话。"""

    def test_usable_channel_returns_none_when_provider_unconfigured(self):
        with patch.object(main, "resolve_chat_provider", side_effect=HTTPException(400, "未配置 Key")):
            self.assertIsNone(chat.usable_channel("modelscope", "Qwen/Qwen3"))

    def test_usable_channel_returns_pair_when_provider_ready(self):
        with patch.object(main, "resolve_chat_provider", return_value=("http://x", {}, "m")):
            self.assertEqual(chat.usable_channel("agnet", "agnes-2.5-flash"), ("agnet", "agnes-2.5-flash"))

    def test_user_model_wins_over_persona_preference(self):
        persona = {"preferred_chat_model": {"provider": "modelscope", "model": "Qwen/Qwen3"}}
        payload = SimpleNamespace(provider="agnet", model="agnes-2.5-flash", ms_model="")
        self.assertEqual(chat.preferred_model_update(payload, persona), {})

    def test_persona_preference_used_only_when_no_model_chosen(self):
        persona = {"preferred_chat_model": {"provider": "agnet", "model": "agnes-2.5-flash"}}
        payload = SimpleNamespace(provider="", model="", ms_model="")
        with patch.object(main, "resolve_chat_provider", return_value=("http://x", {}, "m")):
            self.assertEqual(chat.preferred_model_update(payload, persona),
                             {"provider": "agnet", "model": "agnes-2.5-flash", "ms_model": ""})

    def test_unusable_persona_preference_is_ignored(self):
        persona = {"preferred_chat_model": {"provider": "modelscope", "model": "Qwen/Qwen3"}}
        payload = SimpleNamespace(provider="", model="", ms_model="")
        with patch.object(main, "resolve_chat_provider", side_effect=HTTPException(400, "未配置 Key")):
            self.assertEqual(chat.preferred_model_update(payload, persona), {})


class ChatPersonaStreamTests(unittest.IsolatedAsyncioTestCase):
    def _client(self):
        app = FastAPI()
        app.include_router(chat.router)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    def _patches(self, directory, captured):
        real_compose = persona_visual.compose_system

        def compose(sections, protocol, fallback):
            captured["sections"] = list(sections or [])
            captured["protocol"] = protocol
            return real_compose(sections, protocol, fallback)

        async def read_persona(name, request):
            captured["persona_read"] = name
            return {"id": "custom:one", "prompt": "画师", "preferred_chat_model": {}}

        def trial_context(persona, message):
            captured["context_for"] = (persona["id"], message)
            return ["角色人设：画师"]

        stack = ExitStack()
        for patcher in (
            patch.object(main, "CONVERSATION_DIR", directory),
            patch.object(main, "account_dirname", return_value="account"),
            patch.object(main, "get_api_provider", return_value=None),
            # 指向关闭的本地端口：既不走真网络，也不给上游留重试时间
            patch.object(main, "resolve_chat_provider", return_value=("http://127.0.0.1:9", {}, "test")),
            patch.object(ability_packs, "read_persona", side_effect=read_persona),
            patch.object(ability_packs, "trial_context", side_effect=trial_context),
            patch.object(persona_visual, "compose_system", side_effect=compose),
        ):
            stack.enter_context(patcher)
        return stack

    async def test_first_message_binds_persona_and_keeps_image_protocol(self):
        captured = {}
        with tempfile.TemporaryDirectory() as directory:
            with self._patches(directory, captured):
                async with self._client() as client:
                    body = {"message": "画一只猫", "persona_id": "custom:one",
                            "image_protocol": "IMAGE {\"prompt\": \"...\"}"}
                    response = await client.post("/api/chat/stream", json=body)
                    self.assertEqual(response.status_code, 200, response.text)
                    events = sse_events(response.text)
                    self.assertEqual(events[0]["type"], "meta")
                    conversation = events[0]["conversation"]
                    self.assertEqual(conversation["persona_id"], "custom:one")
                    self.assertEqual(captured["persona_read"], "custom:one")
                    # 人设与出图协议必须同时进系统提示，否则角色会话里模型不知道要输出 IMAGE
                    self.assertIn("角色人设：画师", captured["sections"])
                    self.assertIn("IMAGE {", captured["protocol"])
                    saved = main.load_conversation("account", conversation["id"])
                    self.assertEqual(saved["persona_id"], "custom:one")

    async def test_second_message_keeps_bound_persona_without_payload_field(self):
        captured = {}
        with tempfile.TemporaryDirectory() as directory:
            with self._patches(directory, captured):
                async with self._client() as client:
                    first = await client.post("/api/chat/stream", json={"message": "你好", "persona_id": "custom:one"})
                    conversation_id = sse_events(first.text)[0]["conversation"]["id"]
                    captured.clear()
                    second = await client.post("/api/chat/stream",
                                               json={"message": "继续", "conversation_id": conversation_id})
                    self.assertEqual(second.status_code, 200, second.text)
                    # 前端第二句不带 persona_id 也要继续用会话上绑定的角色
                    self.assertEqual(captured["persona_read"], "custom:one")
                    self.assertEqual(captured["context_for"][1], "继续")

    async def test_changing_persona_mid_conversation_returns_409(self):
        captured = {}
        with tempfile.TemporaryDirectory() as directory:
            with self._patches(directory, captured):
                async with self._client() as client:
                    first = await client.post("/api/chat/stream", json={"message": "你好", "persona_id": "custom:one"})
                    conversation_id = sse_events(first.text)[0]["conversation"]["id"]
                    second = await client.post("/api/chat/stream", json={
                        "message": "换个角色", "conversation_id": conversation_id, "persona_id": "custom:two"})
                    self.assertEqual(second.status_code, 409, second.text)

    async def test_plain_conversation_does_not_read_persona(self):
        captured = {}
        with tempfile.TemporaryDirectory() as directory:
            with self._patches(directory, captured):
                async with self._client() as client:
                    response = await client.post("/api/chat/stream", json={"message": "随便聊聊"})
                    self.assertEqual(response.status_code, 200, response.text)
                    conversation = sse_events(response.text)[0]["conversation"]
                    self.assertNotIn("persona_id", conversation)
                    self.assertNotIn("persona_read", captured)

    async def test_unusable_persona_channel_does_not_override_user_model(self):
        """角色推荐了没配 Key 的渠道时，仍然用页面上选的模型，而不是整轮报错。"""
        captured, calls = {}, []

        def resolve(provider, model, ms_model=""):
            calls.append((provider, model))
            if provider == "modelscope":
                raise HTTPException(400, "未配置 MODELSCOPE_API_KEY")
            return "http://127.0.0.1:9", {}, "test"

        async def read_persona(name, request):
            return {"id": "custom:one", "prompt": "画师",
                    "preferred_chat_model": {"provider": "modelscope", "model": "Qwen/Qwen3"}}

        with tempfile.TemporaryDirectory() as directory:
            with self._patches(directory, captured):
                with patch.object(main, "resolve_chat_provider", side_effect=resolve), \
                        patch.object(ability_packs, "read_persona", side_effect=read_persona):
                    async with self._client() as client:
                        response = await client.post("/api/chat/stream", json={
                            "message": "你好", "persona_id": "custom:one",
                            "provider": "agnet", "model": "agnes-2.5-flash"})
                        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(calls[-1], ("agnet", "agnes-2.5-flash"))


if __name__ == "__main__":
    unittest.main()
