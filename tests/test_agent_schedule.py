import asyncio
import importlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.agent_schedule import tick, worker


class AgentScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_desk_schedule_api_only_exposes_and_accepts_owner_inputs(self):
        import main

        packs = importlib.import_module('routers.ability_packs')
        account = ['alice']
        with (
            TemporaryDirectory() as root,
            patch.object(packs, 'schedule_folder', return_value=Path(root)),
            patch.object(packs, 'read_persona', new=AsyncMock(return_value={'id': 'role-1'})),
            patch.object(packs, '_username', side_effect=lambda request: account[0]),
            patch.object(main, 'account_dirname', side_effect=lambda username=None: username or account[0]),
        ):
            app = FastAPI()
            app.include_router(packs.router)
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url='http://localhost') as client:
                endpoint = '/api/packs/personas/test/schedules'
                response = await client.post(endpoint, json={'task': '摘要资料', 'desk_trigger': True})
                self.assertEqual(response.status_code, 201, response.text)
                item = endpoint + '/' + response.json()['id']
                account[0] = 'bob'
                self.assertEqual((await client.get(endpoint)).json(), {'items': []})
                self.assertEqual((await client.put(item + '/jian', json={'text': 'blocked'})).status_code, 404)
                self.assertEqual((await client.delete(item)).status_code, 404)
                account[0] = 'alice'
                self.assertEqual((await client.put(item + '/jian', json={'text': 'content'})).status_code, 200)
                self.assertEqual((await client.get(endpoint)).json()['items'][0]['task'], '摘要资料')
                self.assertEqual((await client.patch(item, json={'enabled': False})).status_code, 200)
                self.assertEqual((await client.delete(item)).status_code, 200)
                self.assertEqual(list(Path(root).iterdir()), [])

    async def test_private_desk_input_runs_once_even_after_failure_and_restart(self):
        from core.agent_event_bus import AgentEventBus
        from core.agent_schedule import desk_inbox, desk_result_log

        with TemporaryDirectory() as root:
            path = Path(root, 'ability-library', 'schedules', 'private.json')
            inbox = desk_inbox(path)
            inbox.parent.mkdir(parents=True)
            path.write_text(json.dumps({'enabled': True, 'status': 'pending', 'owner': 'alice',
                                        'desk_trigger': True}), encoding='utf-8')
            inbox.write_text('first version', encoding='utf-8')
            execute = AsyncMock(side_effect=[RuntimeError('provider unavailable'), 'processed'])
            bus = AgentEventBus()
            with bus.subscribe('alice') as owner, bus.subscribe('bob', include_shared=True) as other:
                await tick(root, execute, 'first', now=10, event_bus=bus)
                await tick(root, execute, 'second', now=20, event_bus=bus)
                execute.assert_awaited_once()
                self.assertEqual(execute.await_args.args[0]['desk_input'], 'first version')
                self.assertNotIn('first version', path.read_text(encoding='utf-8'))
                self.assertEqual((await owner.get())['type'], 'schedule_running')
                self.assertEqual((await owner.get())['type'], 'schedule_error')
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(other.get(), timeout=0.01)
                inbox.write_text('second version', encoding='utf-8')
                await tick(root, execute, 'second', now=30, event_bus=bus)
                inbox.write_text('first version', encoding='utf-8')
                await tick(root, execute, 'second', now=40, event_bus=bus)
            self.assertEqual(execute.await_count, 2)
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(saved['result'], 'processed')
            self.assertEqual([entry['status'] for entry in saved['history']], ['error', 'done'])
            self.assertEqual(len(saved['desk_fingerprints']), 2)
            log = desk_result_log(path).read_text(encoding='utf-8')
            self.assertIn('processed', log)
            self.assertNotIn('first version', log)

    async def test_cron_recurs_at_fixed_local_offset_and_skips_missed_runs(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory) / "ability-library" / "schedules"
            folder.mkdir(parents=True)
            path = folder / "cron.json"
            monday = datetime(2026, 11, 30, 1, tzinfo=timezone.utc).timestamp()
            path.write_text(json.dumps({
                "enabled": True, "status": "pending", "next_run": monday,
                "cron": "0 9 * * MON-FRI", "utc_offset_minutes": 480, "interval_minutes": 0,
            }), encoding="utf-8")
            execute = AsyncMock(return_value="result")
            friday = monday + 4 * 86400
            await tick(directory, execute, "boot", now=friday)
            await tick(directory, execute, "boot", now=friday)
            execute.assert_awaited_once()
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "done")
            self.assertEqual(saved["next_run"], monday + 7 * 86400)

    async def test_worker_runs_memory_cleanup_on_startup(self):
        import main
        from importlib import import_module

        packs = import_module("routers.ability_packs")
        with TemporaryDirectory() as directory:
            folder = Path(directory) / "ability-library" / "personas" / "role"
            folder.mkdir(parents=True)
            path = folder / "memory.json"
            duplicate = {"text": "brief", "enabled": True, "pinned": False}
            path.write_text(json.dumps({"first": duplicate, "second": duplicate}), encoding="utf-8")
            with (patch("core.agent_schedule._watch_desk", return_value=None),
                  patch("core.agent_schedule.asyncio.sleep", side_effect=StopAsyncIteration)):
                with self.assertRaises(StopAsyncIteration):
                    await worker(directory, AsyncMock(), "boot")
            self.assertEqual(list(packs.read_persona_facts(path)), ["first"])

    async def test_worker_wakes_due_party_run_while_role_model_is_busy(self):
        bound = asyncio.Event()
        busy = asyncio.Event()
        due = asyncio.Event()
        callbacks = []

        def bind(callback):
            callbacks.append(callback)
            if callback:
                bound.set()

        attempts = 0

        def pump():
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                return 0.01
            due.set()
            return None

        async def blocked_role(*args, **kwargs):
            busy.set()
            await asyncio.Future()

        with (TemporaryDirectory() as directory,
              patch('core.agent_schedule._watch_desk', return_value=None),
              patch('core.agent_schedule.tick', side_effect=blocked_role)):
            task = asyncio.create_task(worker(directory, AsyncMock(), 'boot',
                                              pump_party=pump, bind_party_wake=bind))
            try:
                await asyncio.wait_for(bound.wait(), 1)
                await asyncio.wait_for(busy.wait(), 1)
                callbacks[0]()
                await asyncio.wait_for(due.wait(), 1)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.assertIsNone(callbacks[-1])

    async def test_worker_wakes_on_external_desk_file_replacement(self):
        from core.agent_schedule import desk_inbox
        from core.json_store import atomic_write_text

        with TemporaryDirectory() as directory:
            record = Path(directory, 'ability-library', 'schedules', 'fixture.json')
            inbox = desk_inbox(record)
            inbox.parent.mkdir(parents=True)
            record.write_text(json.dumps({'enabled': True, 'status': 'pending', 'owner': 'alice',
                                          'desk_trigger': True}), encoding='utf-8')
            scanned, executed = asyncio.Event(), asyncio.Event()
            received = []

            async def first_scan(*args, **kwargs):
                await tick(*args, **kwargs)
                scanned.set()

            async def execute(item, _library):
                received.append(item['desk_input'])
                executed.set()
                return 'done'

            with patch('core.agent_schedule.tick', side_effect=first_scan):
                task = asyncio.create_task(worker(directory, execute, 'boot'))
                try:
                    await asyncio.wait_for(scanned.wait(), 3)
                    await asyncio.to_thread(atomic_write_text, inbox, 'external edit')
                    await asyncio.wait_for(executed.wait(), 3)
                    self.assertEqual(received, ['external edit'])
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_one_time_failure_is_visible_and_does_not_repeat(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory) / "ability-library" / "schedules"
            folder.mkdir(parents=True)
            path = folder / "once.json"
            path.write_text(json.dumps({
                "enabled": True, "status": "pending", "next_run": 100, "interval_minutes": 0,
            }), encoding="utf-8")
            execute = AsyncMock(side_effect=RuntimeError("model unavailable"))
            await tick(directory, execute, "boot", now=150)
            await tick(directory, execute, "boot", now=200)
            execute.assert_awaited_once()
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "error")
            self.assertFalse(saved["enabled"])
            self.assertTrue(saved["result"])

    async def test_overdue_intervals_run_once_and_interrupted_work_is_marked(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory) / "ability-library" / "schedules"
            folder.mkdir(parents=True)
            path = folder / "run.json"
            record = {"enabled": True, "status": "pending", "next_run": 60, "interval_minutes": 1}
            path.write_text(json.dumps(record), encoding="utf-8")
            execute = AsyncMock(return_value="result")
            await tick(directory, execute, "first", now=190)
            await tick(directory, execute, "first", now=190)
            execute.assert_awaited_once()
            self.assertEqual(execute.await_args.args[1], str(Path(directory) / "ability-library"))
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((saved["status"], saved["result"], saved["next_run"]), ("done", "result", 240))
            saved.update(status="running")
            path.write_text(json.dumps(saved), encoding="utf-8")
            await tick(directory, execute, "second", now=195)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "interrupted")
            self.assertEqual([entry["status"] for entry in saved["history"]], ["done", "interrupted"])
            execute.assert_awaited_once()
