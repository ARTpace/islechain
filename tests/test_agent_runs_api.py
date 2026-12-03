import asyncio
import hashlib
import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from core.agent_contracts import RunStatus, ToolCallStatus
from core.agent_runs import RunManager
from core.agent_store import AgentStore


class AgentRunsApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = TemporaryDirectory(prefix="islechain-run-api-test-")
        self.addCleanup(self.temporary.cleanup)
        self.manager = RunManager(AgentStore(Path(self.temporary.name) / "runs"))

    async def asyncTearDown(self):
        await self.manager.shutdown()

    async def test_combined_list_and_party_steps_respect_account(self):
        import main
        from core import party_engine
        agent_runs = import_module("routers.agent_runs")

        own_id, private_id = "a" * 32, "b" * 32
        self.manager.store.create_run("owner", "canvas-agent", run_id="canvas")
        with (patch.object(main, "AGENT_RUN_MANAGER", self.manager),
              patch.object(main, "account_dirname", return_value="owner"),
              patch.object(main, "ability_path", side_effect=lambda key: Path(self.temporary.name) / key)):
            for run_id, account in ((own_id, "owner"), (private_id, "other")):
                party_engine.save_run(main, {
                    "id": run_id, "created_at": 1000, "status": "done", "options": {"account": account},
                    "steps": [{"id": "step-1", "title": "Review", "status": "done", "result": "private details"}],
                })
            combined = await agent_runs.list_runs(limit=10, include_party=True)
            self.assertEqual([row["run_id"] for row in combined["runs"]], ["canvas", own_id])
            filtered = await agent_runs.list_runs(status="succeeded", limit=10, include_party=True)
            self.assertEqual([row["run_id"] for row in filtered["runs"]], [own_id])
            result = await agent_runs.get_run_events(own_id, after=1, limit=10, source="party")
            self.assertEqual(result["events"], [{"type": "party_step", "step_id": "step-1", "name": "Review",
                                                "status": "done", "cursor": 2}])
            with self.assertRaises(HTTPException) as missing:
                await agent_runs.get_run_events(private_id, after=0, limit=10, source="party")
            self.assertEqual(missing.exception.status_code, 404)

    async def test_queries_events_cancel_and_owner_isolation(self):
        import main
        agent_runs = import_module("routers.agent_runs")

        started = asyncio.Event()
        release = asyncio.Event()

        async def executor(session):
            await session.emit({"type": "progress", "message": "working"})
            started.set()
            await release.wait()
            return {"text": "done"}

        with patch.object(main, "AGENT_RUN_MANAGER", self.manager), \
                patch.object(main, "account_dirname", return_value="owner"):
            run = self.manager.submit("owner", "test", executor)
            await started.wait()
            listed = await agent_runs.list_runs(limit=20)
            self.assertEqual([item["run_id"] for item in listed["runs"]], [run.run_id])
            self.assertEqual((await agent_runs.get_run(run.run_id))["status"], "running")
            events = await agent_runs.get_run_events(run.run_id, after=0, limit=20)
            self.assertTrue(any(item["type"] == "progress" for item in events["events"]))
            with patch.object(main, "account_dirname", return_value="other"):
                with self.assertRaises(HTTPException) as missing:
                    await agent_runs.get_run(run.run_id)
                self.assertEqual(missing.exception.status_code, 404)
                with self.assertRaises(HTTPException) as missing_recovery:
                    await agent_runs.get_run_recovery(run.run_id)
                self.assertEqual(missing_recovery.exception.status_code, 404)
            cancelled = await agent_runs.cancel_run(
                run.run_id, agent_runs.CancelRunRequest(reason="stop")
            )
            self.assertEqual(cancelled["status"], "cancelling")
            await self.manager.wait("owner", run.run_id, timeout=2)
            self.assertEqual((await agent_runs.get_run(run.run_id))["status"], "cancelled")

    async def test_report_is_sanitized_and_recovery_blocks_unknown_calls(self):
        import main
        agent_runs = import_module("routers.agent_runs")

        async def executor(session):
            return {"text": "done", "token": "private-test-token", "nested": {"password": "secret"}}

        with patch.object(main, "AGENT_RUN_MANAGER", self.manager), \
                patch.object(main, "account_dirname", return_value="owner"):
            run = self.manager.submit("owner", "test", executor)
            await self.manager.wait("owner", run.run_id, timeout=2)
            report = await agent_runs.get_run_report(run.run_id)
            self.assertEqual(report["report"]["text"], "done")
            self.assertNotIn("private-test-token", json.dumps(report))
            self.assertNotIn("secret", json.dumps(report))
            self.assertTrue((await agent_runs.get_run_recovery(run.run_id))["resumable"] is False)

            interrupted = self.manager.store.create_run("owner", "test", run_id="interrupted")
            self.manager.store.transition_run(interrupted.run_id, RunStatus.RUNNING, owner="owner")
            step = self.manager.store.create_step(interrupted.run_id, 0, "model", owner="owner", step_id="step-1")
            call = self.manager.store.record_tool_call(
                interrupted.run_id, step.step_id, "fixture.tool", "1", "hash", "operation-1",
                owner="owner", call_id="call-1", status=ToolCallStatus.DISPATCHED,
            )
            self.manager.store.recover_interrupted(owner="owner")
            recovery = await agent_runs.get_run_recovery(interrupted.run_id)
            self.assertFalse(recovery["resumable"])
            self.assertEqual(self.manager.store.get_tool_call(
                interrupted.run_id, call.call_id, "owner"
            ).status, ToolCallStatus.UNKNOWN)

    async def test_successful_cancel_returns_report_and_verified_canvas_match(self):
        import main
        agent_runs = import_module("routers.agent_runs")
        canvas = {"nodes": [{"id": "node-1", "text": "before"}], "connections": []}
        raw = json.dumps(canvas, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        proposal = {"summary": "修改节点", "nodes": [], "updates": [], "connections": []}

        async def executor(session):
            return {"text": "完成", "trace": [], "proposal": proposal}

        with patch.object(main, "AGENT_RUN_MANAGER", self.manager), \
                patch.object(main, "account_dirname", return_value="owner"):
            run = self.manager.submit(
                "owner", "test", executor,
                target={"canvas_id": "canvas-1", "canvas_fingerprint": fingerprint},
            )
            await self.manager.wait("owner", run.run_id, timeout=2)
            matched = await agent_runs.cancel_run(
                run.run_id, agent_runs.CancelRunRequest(canvasFingerprint=raw)
            )
            self.assertEqual(matched["status"], "succeeded")
            self.assertTrue(matched["canvas_matches"])
            self.assertEqual(matched["report"]["proposal"], proposal)
            changed = await agent_runs.cancel_run(
                run.run_id,
                agent_runs.CancelRunRequest(canvasFingerprint=json.dumps({"nodes": []})),
            )
            self.assertFalse(changed["canvas_matches"])
            invalid = await agent_runs.cancel_run(
                run.run_id, agent_runs.CancelRunRequest(canvasFingerprint="not-json")
            )
            self.assertFalse(invalid["canvas_matches"])
            missing = await agent_runs.cancel_run(
                run.run_id, agent_runs.CancelRunRequest()
            )
            self.assertFalse(missing["canvas_matches"])
            self.assertEqual(
                (await agent_runs.get_run_report(run.run_id))["report"]["proposal"],
                proposal,
            )

            legacy = self.manager.submit(
                "owner", "test", executor, target={"canvas_id": "canvas-1"}
            )
            await self.manager.wait("owner", legacy.run_id, timeout=2)
            legacy_result = await agent_runs.cancel_run(
                legacy.run_id, agent_runs.CancelRunRequest(canvasFingerprint=raw)
            )
            self.assertEqual(legacy_result["status"], "succeeded")
            self.assertFalse(legacy_result["canvas_matches"])
            self.assertEqual(legacy_result["report"]["proposal"], proposal)

    async def test_invalid_status_filter_is_rejected(self):
        import main
        agent_runs = import_module("routers.agent_runs")

        with patch.object(main, "AGENT_RUN_MANAGER", self.manager), \
                patch.object(main, "account_dirname", return_value="owner"):
            with self.assertRaises(HTTPException) as rejected:
                await agent_runs.list_runs(status="not-a-state", limit=20)
            self.assertEqual(rejected.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
