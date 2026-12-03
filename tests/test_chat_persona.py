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
canvas_tasks = import_module("routers.canvas_tasks")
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
        app.include_router(canvas_tasks.router)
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

        def trial_context(persona, message, inner_voice=False):
            captured["context_for"] = (persona["id"], message)
            captured["inner_voice"] = inner_voice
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

    async def test_chat_reply_can_be_reopened_from_workspace_history(self):
        chunk = json.dumps({"choices": [{"delta": {"content": "你好！"}}]})
        transport = httpx.MockTransport(lambda _: httpx.Response(
            200, text=f"data: {chunk}\n\ndata: [DONE]\n\n"))
        upstream = SimpleNamespace(AsyncClient=lambda **options: httpx.AsyncClient(transport=transport, **options),
                                   HTTPError=httpx.HTTPError)
        with tempfile.TemporaryDirectory() as directory:
            with (self._patches(directory, {}), patch.object(chat, "httpx", upstream),
                  patch.object(chat, "enabled_server_ids", return_value=[])):
                async with self._client() as client:
                    response = await client.post("/api/chat/stream", json={"message": "你好"})
                    self.assertEqual(response.status_code, 200, response.text)
                    completed = sse_events(response.text)[-1]
                    self.assertEqual(completed["type"], "done", response.text)
                    conversation_id = completed["conversation"]["id"]
                    history = await client.get("/api/conversations", params={"include_roles": True, "limit": 20})
                    self.assertEqual(history.json()["conversations"][0]["id"], conversation_id)
                    replay = await client.get(f"/api/conversations/{conversation_id}")
                    messages = replay.json()["conversation"]["messages"]
                    self.assertEqual([(item["role"], item["content"]) for item in messages],
                                     [("user", "你好"), ("assistant", "你好！")])

    async def test_role_summary_rolls_forward_every_ten_new_complete_turns(self):
        from pathlib import Path

        chunk = json.dumps({"choices": [{"delta": {"content": "新回复"}}]})
        upstream_prompts = []
        def upstream_reply(request):
            upstream_prompts.append(json.loads(request.content)['messages'])
            return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")
        transport = httpx.MockTransport(upstream_reply)
        upstream = SimpleNamespace(AsyncClient=lambda **options: httpx.AsyncClient(transport=transport, **options),
                                   HTTPError=httpx.HTTPError)
        first = '### 重要事实\n- 保留测试事实\n### 事情经过\n- 前十轮已完成'
        second = '### 重要事实\n- 保留测试事实\n### 事情经过\n- 第二批已完成'
        role = {'id': 'custom:one'}
        with (
            tempfile.TemporaryDirectory() as directory,
            self._patches(directory, {}),
            patch.object(main, 'USER_DATA_DIR', directory),
            patch.object(main, 'MAX_HISTORY_MESSAGES', 100),
            patch.object(chat, 'httpx', upstream),
            patch.object(ability_packs, 'resolve_persona', return_value=role),
            patch.object(canvas_tasks, 'canvas_llm', side_effect=[
                {'text': first}, {'text': second}, *([{'text': '旧消息摘要'}] * 3),
            ]) as summarize,
        ):
            record = main.new_conversation('account')
            record.update(persona_id=role['id'], messages=[
                {'role': kind, 'id': f'old-{index}-{kind}', 'content': '升级前会话'}
                for index in range(12) for kind in ('user', 'assistant')
            ])
            record['messages'].append({'role': 'user', 'id': 'no-reply', 'content': '没有完成的旧请求'})
            main.save_conversation('account', record)
            async with self._client() as client:
                for turn in range(1, 21):
                    response = await client.post('/api/chat/stream', json={
                        'conversation_id': record['id'], 'message': f'新问题-{turn:02d}', 'use_tools': False,
                    })
                    self.assertEqual(sse_events(response.text)[-1]['type'], 'done', response.text)
                    if turn in (10, 20):
                        pending = list(ability_packs._ARCHIVE_SUMMARIES.values())
                        if pending:
                            await pending[0]
                    self.assertEqual(summarize.await_count, turn // 10)
                first_call, second_call = [call.args[0].message for call in summarize.await_args_list]
                self.assertNotIn('升级前会话', first_call)
                self.assertNotIn('没有完成的旧请求', first_call)
                self.assertIn('新问题-01', first_call)
                self.assertIn('新问题-10', first_call)
                self.assertIn(first, second_call)
                self.assertIn('新问题-11', second_call)
                self.assertIn('新问题-20', second_call)
                self.assertNotIn('新问题-10', second_call)
                library = Path(directory) / 'ability-library'
                receipt = ability_packs._archive_summary_receipt(library, 'account', record['id'])
                snapshot = ability_packs._archive_session_summary_path(library, role['id'], receipt)
                self.assertEqual(ability_packs.read_memories(snapshot)['active_cursor'], 20)
                self.assertFalse(receipt.exists())
                fork = (await client.post(f"/api/conversations/{record['id']}/fork", json={})).json()['conversation']
                self.assertNotIn('memory_turn', fork)
                self.assertFalse(any('memory_turn' in msg for msg in fork['messages']))
                with patch.object(ability_packs, 'read_persona', return_value={**role, 'memory_auto': False}):
                    response = await client.post('/api/chat/stream', json={
                        'conversation_id': record['id'], 'message': '关闭记忆后的回复', 'use_tools': False,
                    })
                self.assertNotIn('memory_turn', sse_events(response.text)[-1]['message'])
                self.assertEqual(summarize.await_count, 2)
                session = main.load_conversation('account', record['id'])
                self.assertIsNone(ability_packs.recall_active_session_summary(
                    directory, 'other-account', session, session['messages']))
                with patch.object(main, 'MAX_HISTORY_MESSAGES', 3):
                    await client.post('/api/chat/stream', json={
                        'conversation_id': record['id'], 'message': '继续较长的会话', 'use_tools': False,
                    })
                    self.assertTrue(any(second in message.get('content', '') for message in upstream_prompts[-1]))
                    fallback = summarize.await_args.args[0].message
                    self.assertIn('升级前会话', fallback)
                    self.assertNotIn('新问题-01', fallback)
                    self.assertNotIn('新问题-20', fallback)
                    deleted = next(item['id'] for item in session['messages'] if item.get('content') == '新问题-01')
                    remove = await client.post(f"/api/conversations/{record['id']}/messages/delete",
                                               json={'message_ids': [deleted]})
                    self.assertEqual(remove.status_code, 200)
                    await client.post('/api/chat/stream', json={
                        'conversation_id': record['id'], 'message': '删掉源消息后继续', 'use_tools': False,
                    })
                    self.assertFalse(any(second in message.get('content', '') for message in upstream_prompts[-1]))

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

    async def test_named_solo_prompt_and_history_keep_role_profile(self):
        from pathlib import Path

        role = {
            "id": "custom:star", "name": "星琉", "description": "来自月球观测站",
            "identity": "夜班观测员", "prompt": "自然地以角色口吻回答",
            "skill_bindings": [{"skill": "star-chart", "mode": "pin"}],
        }
        prompts = []

        def answer(request):
            prompts.append(json.loads(request.content)["messages"][0]["content"])
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"晚安"}}]}\n\ndata: [DONE]\n\n')

        transport = httpx.MockTransport(answer)
        upstream = SimpleNamespace(AsyncClient=lambda **options: httpx.AsyncClient(transport=transport, **options),
                                   HTTPError=httpx.HTTPError)
        real_context = ability_packs.trial_context
        with tempfile.TemporaryDirectory() as directory:
            with (self._patches(directory, {}), patch.object(chat, "httpx", upstream),
                  patch.object(ability_packs, "read_persona", return_value=role),
                  patch.object(ability_packs, "trial_context", side_effect=real_context),
                  patch.object(ability_packs, "_skill_catalog_for_ratio", return_value={
                      "star-chart": {"name": "star-chart", "body": "能用星图判断方位"}}),
                  patch.object(ability_packs, "memory_path", return_value=Path(directory) / "memory.json"),
                  patch.object(ability_packs, "recall_persona_memory", return_value=""),
                  patch.object(ability_packs, "desk_context", return_value="")):
                async with self._client() as client:
                    payload = {"message": "你好", "persona_id": role["id"], "use_tools": False}
                    first = await client.post("/api/chat/stream", json=payload)
                    first_events = sse_events(first.text)
                    self.assertEqual(first_events[-1]["type"], "done", first.text)
                    cid = first_events[0]["conversation"]["id"]
                    next_turn = await client.post("/api/chat/stream", json={**payload, "conversation_id": cid})
                    self.assertEqual(sse_events(next_turn.text)[-1]["type"], "done", next_turn.text)
                    history = await client.get(f"/api/conversations/{cid}")
                    self.assertEqual(history.json()["conversation"]["persona_id"], role["id"])
                    self.assertEqual(len(prompts), 2)
                    for system in prompts:
                        for part in ("星琉", "来自月球观测站", "夜班观测员", "能用星图判断方位"):
                            self.assertIn(part, system)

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
