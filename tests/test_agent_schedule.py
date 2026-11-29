import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from core.agent_schedule import tick, worker


class AgentScheduleTests(unittest.IsolatedAsyncioTestCase):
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
            with patch("core.agent_schedule.asyncio.sleep", side_effect=StopAsyncIteration):
                with self.assertRaises(StopAsyncIteration):
                    await worker(directory, AsyncMock(), "boot")
            self.assertEqual(list(packs.read_memories(path)), ["first"])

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
