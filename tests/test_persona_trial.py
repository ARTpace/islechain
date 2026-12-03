import asyncio
import json
import io
import zipfile
from importlib import import_module
from pathlib import Path
import tempfile
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
import httpx

import main
ability_packs = import_module("routers.ability_packs")
chat = import_module("routers.chat")
canvas_tasks = import_module("routers.canvas_tasks")
persona_system = import_module("routers.persona_system")


class PersonaTrialTests(unittest.IsolatedAsyncioTestCase):
    async def test_trial_tools_use_only_role_equipment_and_save_trace(self):
        app = FastAPI()
        app.include_router(ability_packs.router)

        async def run_model(*args, emit, **kwargs):
            self.assertEqual(args[4], ["role-equipment"])
            self.assertTrue(kwargs["readonly_tools"])
            await emit({"type": "tool", "name": "Lookup", "status": "completed"})
            return {"text": "Done"}

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, "CONVERSATION_DIR", directory),
                  patch.object(main, "account_dirname", return_value="account"),
                  patch.object(main, "get_api_provider", return_value=None),
                  patch.object(main, "resolve_chat_provider", return_value=("http://model", {}, "test")),
                  patch.object(ability_packs, "read_persona", return_value={"id": "one", "server_ids": ["role-equipment"]}),
                  patch.object(ability_packs, "trial_context", return_value=["Role"]),
                  patch.object(chat.mcp_tools, "servers", return_value=[
                      SimpleNamespace(id="role-equipment", enabled=True),
                  ]),
                  patch.object(chat, "enabled_server_ids", side_effect=AssertionError("global equipment must not be loaded")),
                  patch.object(chat.agent_runtime, "run_model", side_effect=run_model)):
                url = "/api/packs/personas/one/trial"
                result = await client.post(url + "/stream", json={"task": "Look up", "use_tools": True})
                self.assertEqual(result.status_code, 200)
                events = [json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")]
                self.assertEqual([event["type"] for event in events], ["meta", "tool", "delta", "done"])
                saved = (await client.get(url)).json()["conversation"]
                self.assertEqual(saved["messages"][-1]["tool_runs"], [{"name": "Lookup", "status": "completed"}])

    async def test_template_pack_install_list_uninstall(self):
        app = FastAPI()
        app.include_router(ability_packs.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, "USER_DATA_DIR",directory),
                  patch.object(ability_packs, "_username")):
                url = "/api/packs/agent-template-packs"
                pack = {"api_version": 1, "id": "design", "name": "Design", "templates": {"Review": "Review the layout"}}
                self.assertEqual((await client.post(url, json=pack)).status_code, 201)
                self.assertEqual((await client.post(url, json=pack)).status_code, 409)
                self.assertEqual((await client.get(url)).json()["items"], [pack])
                self.assertEqual((await client.delete(url + "/design")).status_code, 200)
                self.assertEqual((await client.get(url)).json()["items"], [])

    async def test_schedule_is_created_with_timezone_and_runs_through_role_model(self):
        from core.agent_schedule import tick

        app = FastAPI()
        app.include_router(ability_packs.router)
        persona = {"id": "one", "prompt": "Design role"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with tempfile.TemporaryDirectory() as directory:
                with (patch.object(main, "USER_DATA_DIR", directory),
                      patch.object(ability_packs, "read_persona", return_value=persona),
                      patch.object(ability_packs, "resolve_persona", return_value=persona),
                      patch.object(ability_packs, "_skill_catalog_for_ratio", return_value={}),
                      patch.object(canvas_tasks, "canvas_llm", return_value={"text": "Design report"}) as model):
                    url = "/api/packs/personas/one/schedules"
                    body = {"task": "Review layout", "start": "2026-11-28T10:00:00"}
                    self.assertEqual((await client.post(url, json=body)).status_code, 422)
                    body["start"] += "+08:00"
                    response = await client.post(url, json=body)
                    self.assertEqual(response.status_code, 201, response.text)
                    record = response.json()
                    endpoint = url + "/" + record["id"]
                    self.assertFalse((await client.patch(endpoint, json={"enabled": False})).json()["enabled"])
                    await tick(directory, ability_packs.execute_scheduled_role, "boot", now=record["next_run"])
                    model.assert_not_awaited()
                    self.assertTrue((await client.patch(endpoint, json={"enabled": True})).json()["enabled"])
                    await tick(directory, ability_packs.execute_scheduled_role, "boot", now=record["next_run"])
                    saved = (await client.get(url)).json()["items"][0]
                    self.assertEqual((saved["status"], saved["result"], saved["enabled"]), ("done", "Design report", False))
                    self.assertIn("Design role", model.await_args.args[0].system_prompt)
                    self.assertEqual((await client.patch(endpoint, json={"enabled": True})).status_code, 409)
                    self.assertEqual((await client.delete(endpoint)).status_code, 200)

    async def test_party_runs_members_before_captain_and_reports_failure(self):
        from fastapi import HTTPException

        app = FastAPI()
        app.include_router(persona_system.router)
        app.include_router(import_module('routers.party_chat').router)
        party = {"id": "design", "members": ["captain", "artist", "missing"], "captain": "captain"}
        async def read_role(key, request):
            if key == "missing":
                raise HTTPException(404)
            return {"id": key, "name": key, "prompt": key}

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, "USER_DATA_DIR",directory),
                  patch.object(persona_system, "_username"),
                  patch.object(persona_system, "_parties", return_value=[party]),
                  patch.object(ability_packs, "read_persona", side_effect=read_role),
                  patch.object(ability_packs, "trial_context", side_effect=lambda role, task: [role["prompt"]]),
                  patch.object(canvas_tasks, "canvas_llm", side_effect=[{"text": "draft"}, {"text": "summary"}]) as model):
                response = await client.post("/api/packs/parties/design/run", json={"need": "Review layout"},
                                             headers={"Accept": "text/event-stream"})
                self.assertEqual(response.status_code, 200, response.text)
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                self.assertEqual([row["status"] for row in events],
                                 ["running", "done", "running", "error", "running", "done"])
                self.assertEqual(model.await_args_list[0].args[0].system_prompt, "artist")
                self.assertIn("draft", model.await_args_list[1].args[0].message)
                saved = await client.get("/api/packs/parties/design/run")
                self.assertTrue(saved.json()["run"]["complete"])
                self.assertEqual(saved.json()["run"]["results"][-1]["text"], "summary")
                # Older versions only wrote the latest-run file.
                legacy = persona_system.party_run_path("design").with_suffix("") / (saved.json()["run"]["id"] + ".json")
                legacy.unlink()
                model.side_effect = [{"text": "revised draft"}, {"text": "revised summary"}]
                continued = await client.post("/api/packs/parties/design/run", json={
                    "need": "Revise the layout", "continue_previous": True,
                    "previous_id": saved.json()["run"]["id"],
                })
                self.assertEqual(continued.status_code, 200)
                self.assertIn("Review layout", model.await_args_list[-2].args[0].message)
                self.assertIn("summary", model.await_args_list[-2].args[0].message)
                history = (await client.get("/api/packs/parties/design/run")).json()
                self.assertEqual(len(history["runs"]), 2)
                original = await client.get("/api/packs/parties/design/run", params={"run_id": saved.json()["run"]["id"]})
                self.assertEqual(original.json()["run"]["task"], "Review layout")
                model.side_effect = [{"text": "artist only"}]
                delegated = await client.post("/api/packs/parties/design/run", json={
                    "need": "Detail the layout", "member_id": "artist",
                })
                self.assertEqual([row["id"] for row in delegated.json()["results"]], ["artist"])
                rejected = await client.post("/api/packs/parties/design/run", json={
                    "need": "Detail the layout", "member_id": "outsider",
                })
                self.assertEqual(rejected.status_code, 422)
                model.side_effect = [{"text": "artist perspective"}, {"text": "captain perspective"}]
                discussion = await client.post("/api/packs/parties/design/run", json={
                    "need": "Discuss the layout", "discussion": True,
                })
                self.assertEqual(discussion.status_code, 200)
                self.assertIn("artist perspective", model.await_args_list[-1].args[0].message)

                quick_history = await client.get('/api/party/teams/design/quick-runs')
                self.assertEqual(quick_history.json()['run']['task'], 'Discuss the layout')
                model.side_effect = [{'text': 'shared endpoint'}]
                quick = await client.post('/api/party/stream', json={
                    'party_id': 'design', 'quick_run': {
                        'need': 'Follow up', 'member_id': 'artist', 'continue_previous': True,
                        'previous_id': saved.json()['run']['id'],
                    },
                })
                self.assertEqual(quick.status_code, 200, quick.text)
                self.assertTrue(quick.headers['content-type'].startswith('text/event-stream'))
                self.assertIn('shared endpoint', quick.text)
                self.assertIn('Review layout', model.await_args.args[0].message)
                self.assertEqual((await client.get('/api/packs/parties/design/run')).json()['run']['task'], 'Follow up')

    async def test_persona_model_updates_use_persona_edit(self):
        app = FastAPI()
        app.include_router(ability_packs.router)
        app.include_router(import_module('routers.party_chat').router)
        role = {'id': 'game:designer', 'name': 'Designer', 'prompt': 'Design rules', 'source': 'game'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, 'USER_DATA_DIR', directory),
                  patch.object(ability_packs, '_username'),
                  patch.object(ability_packs, '_base_personas', return_value=[role]),
                  patch.object(ability_packs, '_skill_catalog_for_ratio', return_value={}),
                  patch.object(main, 'IMAGE_MODELS', {'model-image': {}})):
                url = '/api/packs/personas/game:designer'
                result = await client.put(url, json={'preferred_image_model': {'model': 'model-image'}})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()['preferred_image_model'], {'provider': 'auto', 'model': 'model-image'})
                rejected = await client.put(url, json={'preferred_image_model': {'model': 'unavailable'}})
                self.assertEqual(rejected.status_code, 422, rejected.text)
                compatible = await client.post('/api/party/persona-model', json={
                    'persona_id': 'game:designer', 'kind': 'image', 'model': '',
                })
                self.assertEqual(compatible.json()['preferred_image_model'], {'provider': 'auto', 'model': ''})
                saved = (await client.get(url)).json()
                self.assertEqual(saved['prompt'], 'Design rules')
                self.assertEqual(saved['preferred_image_model'], compatible.json()['preferred_image_model'])
                self.assertEqual(set(ability_packs._persona_overrides()['game:designer']), {'preferred_image_model'})

    async def test_persona_card_round_trip(self):
        from PIL import Image

        app = FastAPI()
        app.include_router(persona_system.router)
        persona = {"name": "Designer", "prompt": "Review layout", "api_key": "secret"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (patch.object(persona_system, "_username"),
                  patch.object(ability_packs, "read_persona", return_value=persona)):
                card = await client.get("/api/packs/personas/designer/export.png")
                self.assertEqual(card.status_code, 200)
                restored = await client.post("/api/packs/personas/import-card", content=card.content)
                self.assertEqual(restored.json()["persona"],
                                 {"name": "Designer", "prompt": "Review layout", "card_version": 3})
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / "thumbnails").mkdir()
                    Image.new("RGB", (12, 8), "green").save(root / "thumbnails" / "source.png")
                    persona.update(id="source", thumbnail="/api/packs/persona-thumbnails/source.png")
                    with (patch.object(persona_system, "_library_dir", return_value=root),
                          patch.object(persona_system, "_persona_file", return_value=root / "personas.json"),
                          patch.object(persona_system, "_persona_overrides", return_value={}),
                          patch.object(ability_packs, "memory_path", side_effect=lambda key: root / key.replace(":", "-") / "memory.json")):
                        (root / "source").mkdir()
                        (root / "source" / "memory.json").write_text(json.dumps({
                            "one": {"text": "grid", "enabled": False, "pinned": True},
                        }), encoding="utf-8")
                        default_card = await client.get("/api/packs/personas/designer/export.png")
                        preview = await client.post("/api/packs/personas/import-card", content=default_card.content)
                        self.assertNotIn("memory", preview.json()["persona"])
                        card = await client.get("/api/packs/personas/designer/export.png?include_memory=true")
                        result = await client.post("/api/packs/personas/import-card?create=true", content=card.content)
                        self.assertEqual(result.status_code, 200, result.text)
                        created = result.json()["persona"]
                        with Image.open(root / "thumbnails" / Path(created["thumbnail"]).name) as portrait:
                            self.assertEqual(portrait.size, (12, 8))
                        entries = ability_packs.read_persona_facts(ability_packs.memory_path(created["id"]))
                        self.assertEqual(len(entries), 1)
                        self.assertFalse(next(iter(entries.values()))["enabled"])
                        self.assertTrue(next(iter(entries.values()))["pinned"])

    async def test_skill_zip_round_trip(self):
        app = FastAPI()
        app.include_router(persona_system.router)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("SKILL.md", "# Layout")
            bundle.writestr("references/detail.md", "Details")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with (patch.object(persona_system, "_username"),
                      patch.object(persona_system, "_library_dir", return_value=root),
                      patch.object(persona_system, "resolve_skill", return_value=root / "skills/layout")):
                    route = "/api/packs/skills/layout"
                    uploaded = await client.post(route + "/import.zip", content=archive.getvalue())
                    self.assertEqual(uploaded.status_code, 200, uploaded.text)
                    downloaded = await client.get(route + "/export.zip")
                    self.assertEqual(downloaded.status_code, 200)
                    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as bundle:
                        self.assertEqual(bundle.read("references/detail.md"), b"Details")
                    self.assertEqual((await client.post(route + "/import.zip", content=archive.getvalue())).status_code, 409)
                    unsafe = io.BytesIO()
                    with zipfile.ZipFile(unsafe, "w") as bundle:
                        bundle.writestr("SKILL.md", "# Layout")
                        bundle.writestr("../outside.md", "unsafe path")
                    self.assertEqual((await client.post("/api/packs/skills/unsafe/import.zip", content=unsafe.getvalue())).status_code, 422)
                    self.assertFalse((root / "skills/unsafe").exists())

    async def test_history_search_archive_restore(self):
        app = FastAPI()
        app.include_router(canvas_tasks.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, "CONVERSATION_DIR", directory),
                  patch.object(main, "account_dirname", return_value="account")):
                record = main.new_conversation("account", "Design Alpha")
                record["messages"] = [{"content": "Earlier discovery"}, {"content": "Latest reply"}]
                main.save_conversation("account", record)
                route = "/api/conversations"
                for query in ("design", "earlier"):
                    results = (await client.get(route, params={"q": query, "limit": 1})).json()
                    self.assertEqual([item["id"] for item in results["conversations"]], [record["id"]])
                archive = f"{route}/{record['id']}/archive"
                self.assertEqual((await client.patch(archive, json={"archived": True})).status_code, 200)
                self.assertEqual((await client.get(route)).json()["conversations"], [])
                results = (await client.get(route, params={"archived": True, "q": "earlier"})).json()
                self.assertEqual(len(results["conversations"]), 1)
                self.assertEqual((await client.patch(archive, json={"archived": False})).status_code, 200)
                self.assertEqual(len((await client.get(route)).json()["conversations"]), 1)

    async def test_role_archive_queues_summary_without_waiting_and_deduplicates_retry(self):
        app = FastAPI()
        app.include_router(canvas_tasks.router)
        persona = {'id': 'custom:archive'}
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []
        draft = '重要事实：保留归档事实\n事情经过：完成记录 token=fixture-secret'
        summary = '### 重要事实\n- 保留归档事实\n### 事情经过\n- 完成记录'

        async def model(payload):
            calls.append(payload.message)
            started.set()
            await release.wait()
            if len(calls) == 1:
                return {'text': draft}
            if len(calls) == 2:
                return {'text': summary}
            return {'text': '[{"text":"保留归档事实"}]'}

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, 'USER_DATA_DIR', directory),
                  patch.object(main, 'CONVERSATION_DIR', directory),
                  patch.object(main, 'account_dirname', return_value='alice'),
                  patch.object(ability_packs, 'resolve_persona', return_value=persona),
                  patch.object(canvas_tasks, 'canvas_llm', side_effect=model)):
                session = main.new_conversation('alice', '角色试聊')
                session.update(persona_id=persona['id'], messages=[{'role': 'user', 'content': '归档事实'}])
                main.save_conversation('alice', session)
                url = f"/api/conversations/{session['id']}/archive"
                response = await asyncio.wait_for(client.patch(url, json={'archived': True}), timeout=1)
                self.assertEqual(response.status_code, 200)
                await asyncio.wait_for(started.wait(), timeout=1)
                work, = ability_packs._ARCHIVE_SUMMARIES.values()
                self.assertFalse(work.done())
                self.assertEqual((await client.patch(url, json={'archived': True})).status_code, 200)
                self.assertTrue(main.load_conversation('alice', session['id'])['archived_at'])
                release.set()
                await work
                await ability_packs.retry_archived_role_summaries(directory)
                self.assertEqual(calls[::2], ['用户：归档事实', '用户：归档事实'])
                self.assertIn('完成记录', calls[1])
                self.assertNotIn('用户：归档事实', calls[1])
                self.assertNotIn('fixture-secret', calls[1])
                memory = ability_packs.memory_path(persona['id'])
                summary_path, = (memory.parent / 'memory' / 'summaries').glob('*.json')
                snapshot = ability_packs.read_memories(summary_path)
                self.assertEqual(snapshot['summary'], summary)
                self.assertEqual(snapshot['conversation_id'], session['id'])
                self.assertFalse(ability_packs._ARCHIVE_SUMMARIES)
                self.assertEqual((await client.patch(url, json={'archived': False})).status_code, 200)
                self.assertEqual((await client.patch(url, json={'archived': True})).status_code, 200)
                work, = ability_packs._ARCHIVE_SUMMARIES.values()
                await work
                self.assertEqual(len(calls), 3)
                self.assertTrue(ability_packs.read_persona_facts(memory))
                self.assertEqual((await client.delete(url.removesuffix('/archive'))).status_code, 200)
                self.assertFalse(summary_path.exists())

    async def test_preview_stream_restore_and_isolation(self):
        persona = {"id": "one", "prompt": "ROLE_ONE", "skill_bindings": [
            {"skill": "layout", "mode": "auto"},
            {"skill": "disabled", "mode": "pin", "enabled": False},
        ]}
        catalog = {name: {"name": name, "description": name, "body": body}
                   for name, body in (("layout", "SKILL_BODY"), ("disabled", "DISABLED_BODY"))}
        requests = []
        closed = []
        upstream = httpx.Response(200)

        async def lines():
            yield 'data: {"choices":[{"delta":{"content":"reply"}}]}'
            yield "data: [DONE]"

        upstream.aiter_lines = lines

        @asynccontextmanager
        async def fake_stream(client, method, url, **kwargs):
            requests.append(kwargs["json"])
            try:
                yield upstream
            finally:
                closed.append(True)

        app = FastAPI()
        app.include_router(ability_packs.router)
        app.include_router(chat.router)
        one = "/api/packs/personas/one/trial"
        two = "/api/packs/personas/two/trial"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            with (tempfile.TemporaryDirectory() as directory,
                  patch.object(main, "CONVERSATION_DIR", directory),
                  patch.object(main, "account_dirname", return_value="account"),
                  patch.object(main, "USER_DATA_DIR",directory),
                  patch.object(main, "resolve_chat_provider", return_value=("http://model", {}, "test")),
                  patch.object(main, "get_api_provider", return_value=None),
                  patch.object(ability_packs, "_username"),
                  patch.object(ability_packs, "_skill_catalog_for_ratio", return_value=catalog),
                  patch.object(ability_packs, "_find_persona", side_effect=lambda name, **_: (
                      persona if name == "one" else {"id": "two", "prompt": "ROLE_TWO"}
                  )),
                  patch.object(chat.mcp_tools, "servers", return_value=[
                      SimpleNamespace(id="role-equipment", enabled=True),
                  ]),
                  patch.object(httpx.AsyncClient, "stream", fake_stream)):
                memory_base = "/api/packs/personas/one/memory"
                desk = "/api/packs/personas/one/desk"
                self.assertEqual((await client.get(desk)).json()["text"], "")
                note = await client.put(desk, json={"text": "Layout notes", "revision": ""})
                self.assertEqual(note.status_code, 200)
                self.assertEqual((await client.get(desk)).json(), note.json())
                self.assertEqual((await client.put(desk, json={"text": "Stale update"})).status_code, 409)
                self.assertEqual((await client.get("/api/packs/personas/two/desk")).json()["text"], "")
                attachment = {"file": ("layout.txt", b"layout reference")}
                self.assertEqual((await client.post(desk + "/files", files=attachment)).status_code, 200)
                self.assertEqual((await client.post(desk + "/files", files=attachment)).status_code, 409)
                self.assertEqual((await client.get(desk + "/files/layout.txt")).content, b"layout reference")
                self.assertEqual((await client.get("/api/packs/personas/two/desk/files")).json()["items"], [])
                self.assertEqual((await client.delete(desk + "/files/layout.txt")).status_code, 200)
                self.assertEqual((await client.get(desk + "/files/layout.txt")).status_code, 404)
                memory = memory_base + "/b5f55e87-3000-467c-8229-9731c2506e19"
                self.assertEqual((await client.put(memory, json={"text": "界面布局偏好"})).status_code, 200)
                chinese = (await client.post(one, json={"task": "请调整布局的间距"})).json()["sections"]
                self.assertIn("界面布局偏好", "\n".join(chinese))
                duplicate = memory_base + "/7233b800-f44a-457c-ad86-23da2feb4c44"
                self.assertEqual((await client.put(duplicate, json={"text": "界面布局偏好", "pinned": True})).status_code, 200)
                recalled = (await client.post(one, json={"task": "请调整布局的间距"})).json()["sections"]
                self.assertEqual("\n".join(recalled).count("界面布局偏好"), 1)
                self.assertEqual((await client.post(memory_base + "/deduplicate")).json()["removed"], 0)
                self.assertEqual((await client.put(duplicate, json={"text": "界面布局偏好"})).status_code, 200)
                self.assertEqual((await client.post(memory_base + "/deduplicate")).json()["removed"], 1)
                self.assertEqual((await client.delete(duplicate)).status_code, 200)
                preview = (await client.post(one, json={"task": "layout please"})).json()["sections"]
                self.assertEqual((await client.get(memory_base)).json()["items"][0]["text"], "界面布局偏好")
                response = await client.post(one + "/stream", json={"task": "layout please"})
                self.assertEqual(response.status_code, 200, response.text)
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                self.assertEqual([event["type"] for event in events], ["meta", "delta", "done"])
                self.assertEqual(requests[-1]["messages"][0]["content"], "\n\n".join(preview))
                self.assertIn("SKILL_BODY", "\n".join(preview))
                self.assertNotIn("DISABLED_BODY", "\n".join(preview))
                conversation_id = events[-1]["conversation"]["id"]
                payload = {"task": "another request", "conversation_id": conversation_id}
                quoted_payload = {**payload, "quote_id": events[-1]["message"]["id"]}
                invalid_quote = await client.post(one + "/stream", json={**payload, "quote_id": "missing"})
                self.assertEqual(invalid_quote.status_code, 404)
                self.assertEqual((await client.put(memory, json={"text": "界面布局偏好", "enabled": False})).status_code, 200)
                disabled = (await client.post(one, json={"task": "请调整布局的间距"})).json()["sections"]
                self.assertNotIn("界面布局偏好", "\n".join(disabled))
                self.assertEqual((await client.post(two + "/stream", json=payload)).status_code, 409)
                self.assertEqual((await client.get(two)).json()["conversation"], None)
                self.assertEqual((await client.post(one + "/stream", json=quoted_payload)).status_code, 200)
                self.assertIn("reply", requests[-1]["messages"][-1]["content"])
                self.assertEqual([msg["role"] for msg in requests[-1]["messages"]],
                                 ["system", "user", "assistant", "user"])
                self.assertNotIn("SKILL_BODY", requests[-1]["messages"][0]["content"])
                restored = (await client.get(one)).json()["conversation"]
                self.assertEqual(restored["id"], conversation_id)
                self.assertEqual(len(restored["messages"]), 4)
                resumed = await client.post("/api/chat/stream", json={
                    "conversation_id": conversation_id, "message": "Continue in chat", "system_prompt": "Override",
                })
                self.assertEqual(resumed.status_code, 200)
                self.assertIn("ROLE_ONE", requests[-1]["messages"][0]["content"])
                self.assertNotIn("Override", requests[-1]["messages"][0]["content"])
                self.assertEqual(restored["messages"][2]["quote"]["id"], quoted_payload["quote_id"])
                another = await client.post(one + "/stream", json={"task": "New trial"})
                self.assertEqual(another.status_code, 200)
                previous = (await client.get(one, params={"conversation_id": conversation_id})).json()
                self.assertEqual(previous["conversation"]["id"], conversation_id)
                self.assertEqual(len(previous["sessions"]), 2)
                self.assertEqual((await client.get(two, params={"conversation_id": conversation_id})).status_code, 404)
                self.assertEqual(main.list_conversations("account"), [])
                trial = await ability_packs.stream_persona_trial(
                    "one", ability_packs.PersonaTrial(task="stop", conversation_id=conversation_id), None
                )
                before = len(closed)
                iterator = trial.body_iterator
                self.assertIn('"meta"', await anext(iterator))
                self.assertIn('"delta"', await anext(iterator))
                await iterator.aclose()
                self.assertEqual(len(closed), before + 1)
                self.assertEqual(len((await client.get(one)).json()["conversation"]["messages"]), 7)
                with patch.object(main, "MAX_HISTORY_MESSAGES", 2):
                    self.assertEqual((await client.post(one + "/stream", json=payload)).status_code, 200)
                messages = requests[-1]["messages"]
                self.assertEqual(len(messages), 3)
                self.assertIn("layout please", messages[1]["content"])
                self.assertFalse(any(item["content"] == "stop" for item in messages))
                record = main.load_conversation("account", conversation_id)
                record["messages"][-1]["content"] = "x" * 25000
                # Simulate an upgraded conversation whose older messages
                # predate the background summary's turn tracking.
                for message in record["messages"]:
                    message.pop("memory_turn", None)
                    message.pop("memory_user_id", None)
                main.save_conversation("account", record)
                self.assertEqual((await client.post(one + "/stream", json=payload)).status_code, 200)
                budgeted = requests[-1]["messages"]
                self.assertEqual(budgeted[-1]["content"], payload["task"])
                self.assertLess(len(budgeted[1]["content"]), 2100)
                self.assertFalse(any("x" * 241 in item["content"] for item in budgeted))
                with (patch.object(main, "MAX_HISTORY_MESSAGES", 2),
                      patch.object(canvas_tasks, "canvas_llm", return_value={"text": "Keep the compact layout"}) as summarize):
                    self.assertEqual((await client.post(one + "/stream", json=payload)).status_code, 200)
                    self.assertIn("Keep the compact layout", requests[-1]["messages"][1]["content"])
                    self.assertEqual((await client.post(one + "/stream", json=payload)).status_code, 200)
                    summarize.assert_awaited_once()
                    self.assertIn("Keep the compact layout", requests[-1]["messages"][1]["content"])
                record = main.load_conversation("account", conversation_id)
                record["messages"][0]["content"] = "Updated original request"
                main.save_conversation("account", record)
                with (patch.object(main, "MAX_HISTORY_MESSAGES", 2),
                      patch.object(canvas_tasks, "canvas_llm", side_effect=TimeoutError)):
                    self.assertEqual((await client.post(one + "/stream", json=payload)).status_code, 200)
                    self.assertIn("较早对话摘录", requests[-1]["messages"][1]["content"])
                self.assertNotIn("history_summary", main.load_conversation("account", conversation_id))
                with patch.object(chat.agent_runtime, "run_model", side_effect=RuntimeError("model failed")):
                    failed = await client.post("/api/chat/stream", json={"message": "test", "use_tools": True})
                events = [json.loads(line[6:]) for line in failed.text.splitlines() if line.startswith("data: ")]
                self.assertEqual([event["type"] for event in events], ["meta", "error"])
                failed_id = events[0]["conversation"]["id"]
                self.assertEqual(len(main.load_conversation("account", failed_id)["messages"]), 1)
                cleaned = asyncio.Event()

                async def running_model(*args, stream_text, **kwargs):
                    try:
                        await stream_text("partial")
                        await asyncio.Future()
                    finally:
                        cleaned.set()

                with patch.object(chat.agent_runtime, "run_model", side_effect=running_model):
                    response = await chat.stream_chat(main.ChatRequest(message="cancel", use_tools=True), None)
                    iterator = response.body_iterator
                    self.assertIn('"meta"', await anext(iterator))
                    self.assertIn('"delta"', await anext(iterator))
                    await iterator.aclose()
                self.assertTrue(cleaned.is_set())
