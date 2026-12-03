import asyncio
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from core import agent_runtime as canvas_agent
from core.agent_contracts import (
    PolicyContext,
    RiskLevel,
    SideEffect,
    ToolCallStatus,
    ToolDescriptor,
    ToolResult,
    ToolResultStatus,
)
from core.agent_runs import RunManager, RunRecorder, RunSession
from core.agent_store import AgentStore, StoreError
from core.agent_tools import ToolGateway


class RunManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = AgentStore(self.root)
        self.manager = RunManager(self.store)
        self.addAsyncCleanup(self.manager.shutdown)

    def run_directory(self, run_id, owner="owner-1"):
        owner_key = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        return self.root / owner_key / run_id

    def persisted_text(self, run_id, owner="owner-1"):
        directory = self.run_directory(run_id, owner)
        return "\n".join(
            path.read_text(encoding="utf-8")
            for path in directory.rglob("*")
            if path.is_file()
        )

    async def test_submit_persists_before_background_execution_and_succeeds(self):
        started = asyncio.Event()
        release = asyncio.Event()
        sessions = []

        async def executor(session):
            sessions.append(session)
            started.set()
            await release.wait()
            return {"answer": "done", "count": 2}

        run = self.manager.submit(
            "owner-1",
            "chat",
            executor,
            target={"canvas": "canvas-1"},
            config_snapshot={"model": "offline"},
            budget={"rounds": 2},
            run_id="run-submit",
        )

        self.assertEqual(run.status.value, "queued")
        self.assertEqual(self.store.get_run(run.run_id, "owner-1").status.value, "queued")
        self.assertTrue((self.run_directory(run.run_id) / "run.json").is_file())
        self.assertEqual(sessions, [])
        await asyncio.wait_for(started.wait(), 1)
        self.assertEqual(self.manager.get("owner-1", run.run_id).status.value, "running")
        self.assertIsInstance(sessions[0], RunSession)
        self.assertEqual(sessions[0].run_id, run.run_id)
        self.assertEqual(sessions[0].owner, "owner-1")
        self.assertIs(sessions[0].store, self.store)
        self.assertIsInstance(sessions[0].recorder, RunRecorder)

        release.set()
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(finished.report, {"answer": "done", "count": 2})
        self.assertEqual(self.manager.report("owner-1", run.run_id), finished.report)
        self.assertEqual(
            [event["type"] for event in self.manager.events("owner-1", run.run_id)],
            ["run_started", "run_finished"],
        )
        self.assertEqual(self.manager.events("owner-1", run.run_id, after=1, limit=1)[0]["cursor"], 2)
        self.assertIsNone(self.manager.get("owner-2", run.run_id))

    async def test_idempotency_never_starts_a_second_executor(self):
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []
        duplicates = []

        async def executor(session):
            calls.append(session.run_id)
            started.set()
            await release.wait()
            return {"ok": True}

        async def duplicate_executor(session):
            duplicates.append(session.run_id)
            return {"wrong": True}

        request = dict(target={"canvas": "c1"}, budget={"rounds": 1})
        first = self.manager.submit(
            "owner-1", "chat", executor, idempotency_key="same-request", **request,
        )
        second = self.manager.submit(
            "owner-1", "chat", duplicate_executor, idempotency_key="same-request", **request,
        )
        self.assertEqual(first.run_id, second.run_id)
        await asyncio.wait_for(started.wait(), 1)
        release.set()
        await self.manager.wait("owner-1", first.run_id, timeout=1)
        third = self.manager.submit(
            "owner-1", "chat", duplicate_executor, idempotency_key="same-request", **request,
        )
        self.assertEqual(third.run_id, first.run_id)
        self.assertEqual(calls, [first.run_id])
        self.assertEqual(duplicates, [])
        with self.assertRaises(StoreError):
            self.manager.submit(
                "owner-1", "chat", executor, target={"canvas": "changed"},
                budget={"rounds": 1}, idempotency_key="same-request",
            )

    async def test_run_id_is_unique_per_owner_but_scoped_by_owner(self):
        calls = []

        async def executor(session):
            calls.append((session.owner, session.run_id))
            return {"ok": True}

        first = self.manager.submit("owner-1", "chat", executor, run_id="shared-id")
        await self.manager.wait("owner-1", first.run_id, timeout=1)
        with self.assertRaises(StoreError):
            self.manager.submit("owner-1", "chat", executor, run_id="shared-id")
        second = self.manager.submit("owner-2", "chat", executor, run_id="shared-id")
        await self.manager.wait("owner-2", second.run_id, timeout=1)
        self.assertEqual(calls, [("owner-1", "shared-id"), ("owner-2", "shared-id")])

    async def test_success_report_is_sanitized_without_mutating_executor_result(self):
        original = {
            "safe": "kept",
            "token": "report-token-secret",
            "nested": {"password": "report-password-secret", "ok": 3},
            "Authorization": "report-auth-secret",
            "items": [{"api_key": "report-key-secret"}, "visible"],
            "nan": float("nan"),
            "bad": object(),
        }

        async def executor(session):
            return original

        run = self.manager.submit("owner-1", "chat", executor)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(finished.report["safe"], "kept")
        self.assertEqual(finished.report["nested"], {"ok": 3})
        self.assertEqual(finished.report["items"], [{}, "visible"])
        json.dumps(finished.report, allow_nan=False)
        self.assertNotIn("report-token-secret", self.persisted_text(run.run_id))
        self.assertEqual(original["token"], "report-token-secret")
        self.assertTrue(math.isnan(original["nan"]))
        self.assertIsInstance(original["bad"], object)

    async def test_report_preserves_proposal_prompts_but_redacts_credentials(self):
        secret = "proposal-credential-secret"
        long_prompt = "画面细节" * 900
        extension_definition = json.dumps({
            "fields": [{"key": "prompt", "label": "Custom extension prompt"}],
        }, ensure_ascii=False)
        original = {
            "text": "done",
            "prompt": "raw-request-prompt",
            "messages": [{"role": "user", "content": "raw-request-message"}],
            "proposal": {
                "summary": "已校验的画布候选",
                "nodes": [{
                    "id": "audio-1",
                    "type": "extension",
                    "fields": {
                        "audioPrompt": long_prompt,
                        "modelPrompt": "model prompt",
                        "systemPrompt": "system prompt",
                        "prompt": "custom prompt value",
                        "nodeDefinition": extension_definition,
                    },
                }],
                "connections": [],
                "credentials": {"token": secret},
                "messages": [{"content": "raw-proposal-message"}],
                "arguments": {"password": secret},
            },
            "trace": [{"arguments": {"password": secret}, "message": "kept"}],
        }

        async def executor(session):
            return original

        run = self.manager.submit("owner-1", "canvas-agent", executor)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        report = self.manager.report("owner-1", run.run_id)
        fields = report["proposal"]["nodes"][0]["fields"]
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(fields["audioPrompt"], long_prompt)
        self.assertEqual(fields["modelPrompt"], "model prompt")
        self.assertEqual(fields["systemPrompt"], "system prompt")
        self.assertEqual(fields["prompt"], "custom prompt value")
        self.assertEqual(fields["nodeDefinition"], extension_definition)
        self.assertNotIn("prompt", report)
        self.assertNotIn("messages", report)
        self.assertNotIn("credentials", report["proposal"])
        self.assertNotIn("messages", report["proposal"])
        self.assertNotIn("arguments", report["proposal"])
        self.assertEqual(report["trace"], [{"message": "kept"}])
        self.assertNotIn(secret, self.persisted_text(run.run_id))
        self.assertNotIn("raw-request-prompt", self.persisted_text(run.run_id))
        self.assertNotIn("raw-proposal-message", self.persisted_text(run.run_id))
        self.assertEqual(original["proposal"]["credentials"]["token"], secret)

    async def test_report_redacts_camel_case_inline_credentials(self):
        secrets = {
            "access": "inline-access-token-secret",
            "client": "inline-client-secret-value",
            "quoted": "inline-quoted-api-key-secret",
        }
        original = {
            "access": f"accessToken={secrets['access']}",
            "client": f"clientSecret: {secrets['client']}",
            "quoted": '{"apiKey": "' + secrets['quoted'] + '"}',
            "safe": "ordinary prose without credentials",
        }

        async def executor(session):
            return original

        run = self.manager.submit("owner-1", "chat", executor)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(
            finished.report,
            {
                "access": "[redacted]",
                "client": "[redacted]",
                "quoted": "[redacted]",
                "safe": "ordinary prose without credentials",
            },
        )
        persisted = self.persisted_text(run.run_id)
        for secret in secrets.values():
            self.assertNotIn(secret, persisted)

    async def test_report_checks_sensitive_keys_before_truncation(self):
        secret = "long-key-credential-secret"
        long_prompt_key = "x" * 128 + "prompt"
        original = {
            "a" * 128 + "accessToken": secret,
            "b" * 128 + "client_secret": secret,
            "proposal": {"nodes": [{"fields": {long_prompt_key: "合法提示词"}}]},
        }

        async def executor(session):
            return original

        run = self.manager.submit("owner-1", "canvas-agent", executor)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(set(finished.report), {"proposal"})
        fields = finished.report["proposal"]["nodes"][0]["fields"]
        self.assertEqual(list(fields.values()), ["合法提示词"])
        self.assertNotIn(secret, self.persisted_text(run.run_id))

    async def test_executor_exception_fails_without_persisting_raw_error(self):
        secret = "raw-exception-token-secret"

        async def executor(session):
            raise RuntimeError(secret)

        run = self.manager.submit("owner-1", "chat", executor)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "failed")
        self.assertEqual(finished.report["error_code"], "executor_error")
        self.assertNotIn(secret, self.persisted_text(run.run_id))
        self.assertEqual(
            [event["type"] for event in self.manager.events("owner-1", run.run_id)],
            ["run_started", "run_failed"],
        )

    async def test_explicit_cancel_and_non_user_cancellation_are_distinct(self):
        started = asyncio.Event()

        async def blocking_executor(session):
            started.set()
            await asyncio.Event().wait()

        run = self.manager.submit("owner-1", "chat", blocking_executor)
        await asyncio.wait_for(started.wait(), 1)
        cancelling = self.manager.cancel("owner-1", run.run_id, reason="user stop")
        self.assertEqual(cancelling.status.value, "cancelling")
        self.assertEqual(cancelling.cancel_reason, "user stop")
        cancelled = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(cancelled.status.value, "cancelled")
        self.assertEqual(cancelled.cancel_reason, "user stop")
        self.assertIn("run_cancelled", [event["type"] for event in self.manager.events("owner-1", run.run_id)])
        self.assertEqual(self.manager.cancel("owner-1", run.run_id), cancelled)

        async def disconnected_executor(session):
            raise asyncio.CancelledError

        disconnected = self.manager.submit("owner-1", "chat", disconnected_executor)
        interrupted = await self.manager.wait("owner-1", disconnected.run_id, timeout=1)
        self.assertEqual(interrupted.status.value, "interrupted")
        self.assertTrue(interrupted.report["resume_required"])
        self.assertIn("run_interrupted", [
            event["type"] for event in self.manager.events("owner-1", disconnected.run_id)
        ])

    async def test_cancel_without_active_task_handles_queued_and_running_conservatively(self):
        queued = self.store.create_run("owner-1", "chat", run_id="queued-idle")
        cancelled = self.manager.cancel("owner-1", queued.run_id, reason="not started")
        self.assertEqual(cancelled.status.value, "cancelled")
        self.assertEqual(cancelled.cancel_reason, "not started")

        running = self.store.create_run("owner-1", "chat", run_id="running-idle")
        self.store.transition_run(running.run_id, "running", owner="owner-1")
        interrupted = self.manager.cancel("owner-1", running.run_id, reason="connection lost")
        self.assertEqual(interrupted.status.value, "interrupted")
        self.assertEqual(interrupted.cancel_reason, "connection lost")
        self.assertTrue(interrupted.report["resume_required"])
        self.assertNotEqual(interrupted.status.value, "cancelled")
        self.assertEqual(
            [event["type"] for event in self.manager.events("owner-1", running.run_id)],
            ["cancel_requested", "run_interrupted"],
        )

    async def test_resume_uses_caller_executor_after_safe_interruption(self):
        async def disconnected(session):
            raise asyncio.CancelledError

        run = self.manager.submit("owner-1", "chat", disconnected)
        await self.manager.wait("owner-1", run.run_id, timeout=1)
        calls = []

        async def replacement(session):
            calls.append(session.run_id)
            self.assertEqual(session.store.get_run(session.run_id, session.owner).config_snapshot, {})
            return {"resumed": True}

        queued = self.manager.resume("owner-1", run.run_id, replacement)
        self.assertEqual(queued.status.value, "queued")
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")
        self.assertEqual(finished.report, {"resumed": True})
        self.assertEqual(calls, [run.run_id])
        self.assertIn("run_resumed", [event["type"] for event in self.manager.events("owner-1", run.run_id)])

    async def test_stale_done_callback_does_not_interrupt_resumed_run(self):
        async def disconnected(session):
            raise asyncio.CancelledError

        run = self.manager.submit("owner-1", "chat", disconnected)
        await self.manager.wait("owner-1", run.run_id, timeout=1)
        stale = asyncio.create_task(asyncio.sleep(0))
        await stale
        key = ("owner-1", run.run_id)
        self.manager._tasks[key] = stale
        release = asyncio.Event()

        async def replacement(session):
            await release.wait()
            return {"resumed": True}

        self.manager.resume("owner-1", run.run_id, replacement)
        self.manager._task_done(key, stale)
        self.assertEqual(self.manager.get("owner-1", run.run_id).status.value, "queued")
        release.set()
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "succeeded")

    async def test_resume_is_blocked_by_dispatched_or_unknown_tool_calls(self):
        calls = []

        async def executor(session):
            calls.append(session.run_id)
            return {"should": "not run"}

        for index, status in enumerate((ToolCallStatus.DISPATCHED, ToolCallStatus.UNKNOWN)):
            run_id = f"blocked-{index}"
            run = self.store.create_run("owner-1", "chat", run_id=run_id)
            self.store.create_step(run_id, 0, "model", owner="owner-1", step_id="round-1")
            call = self.store.record_tool_call(
                run_id, "round-1", "demo.write", "1", "a" * 64, f"op-{index}",
                owner="owner-1", status=status,
            )
            self.store.transition_run(run_id, "running", owner="owner-1")
            self.store.transition_run(run_id, "interrupted", owner="owner-1")
            with self.subTest(status=status.value):
                with self.assertRaises(StoreError):
                    self.manager.resume("owner-1", run_id, executor)
                self.assertEqual(self.store.get_run(run_id, "owner-1").status.value, "interrupted")
                self.assertEqual(self.store.get_tool_call(run_id, call.call_id, "owner-1").status, status)
        self.assertEqual(calls, [])

    async def test_worker_process_exit_after_dispatch_is_visible_and_never_replayed(self):
        worker = """
import os, sys
from core.agent_runs import RunRecorder
from core.agent_store import AgentStore
store = AgentStore(sys.argv[1])
run = store.create_run('owner-1', 'canvas-agent', run_id='fixture-crash')
store.transition_run(run.run_id, 'running', owner=run.owner)
recorder = RunRecorder(store, run.run_id, run.owner)
call_id = recorder.prepare(tool_name='write', tool_revision='1',
    arguments_hash='a' * 64, operation_id='fixture-op', step_id='round-0')
recorder.dispatched(call_id)
os._exit(42)
"""
        result = await asyncio.to_thread(subprocess.run, [sys.executable, '-c', worker, str(self.root)],
                                         cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 42, result.stderr.decode(errors='replace'))
        recovered, = self.store.recover_interrupted('owner-1')
        self.assertEqual(recovered.status.value, 'interrupted')
        self.assertTrue(recovered.report['resume_required'])
        call, = self.store.list_tool_calls(recovered.run_id, recovered.owner)
        self.assertEqual(call.status, ToolCallStatus.UNKNOWN)
        events = self.store.read_events(recovered.run_id, owner=recovered.owner)
        self.assertEqual(events[-1]['type'], 'run_interrupted')
        self.assertEqual(events[-1]['payload']['unconfirmed_calls'], 1)
        self.assertEqual(self.store.recover_interrupted('owner-1'), [])
        with self.assertRaises(StoreError):
            self.manager.resume(recovered.owner, recovered.run_id, AsyncMock())

    async def test_event_sanitization_is_recursive_bounded_and_json_safe(self):
        cyclic = {}
        cyclic["self"] = cyclic
        original = {
            "type": "progress",
            "message": "x" * 5000,
            "notice": "private-test-token",
            "token": "event-token-secret",
            "nested": {"headers": {"Authorization": "event-auth-secret"}, "safe": "yes"},
            "items": [{"password": "event-password-secret"}, "visible"],
            "nan": float("inf"),
            "cyclic": cyclic,
            "bad": object(),
            "many": list(range(500)),
        }

        async def executor(session):
            await session.emit(original)
            await session.emit({
                "type": "explicit-payload",
                "payload": {"api_key": "event-key-secret", "arguments": {"secret": "hidden"}},
                "step_id": "round-1",
            })
            await session.emit({
                "type": "list-payload",
                "payload": ["safe", {"token": "list-token-secret"}],
            })
            return {}

        run = self.manager.submit("owner-1", "chat", executor)
        await self.manager.wait("owner-1", run.run_id, timeout=1)
        events = self.manager.events("owner-1", run.run_id)
        payload = events[1]["payload"]
        self.assertEqual(events[1]["message"], payload["message"])
        self.assertEqual(payload["notice"], "[redacted]")
        self.assertEqual(payload["nested"], {"safe": "yes"})
        self.assertEqual(payload["items"], [{}, "visible"])
        self.assertLessEqual(len(payload["message"]), 2000)
        self.assertLessEqual(len(payload["many"]), 100)
        self.assertLessEqual(len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")), 48 * 1024)
        self.assertEqual(events[2]["payload"], {"step_id": "round-1"})
        self.assertEqual(events[2]["step_id"], "round-1")
        self.assertEqual(events[3]["payload"], {"data": ["safe", {}]})
        self.assertEqual(events[3]["data"], ["safe", {}])
        self.assertEqual(original["token"], "event-token-secret")
        self.assertIs(original["cyclic"]["self"], original["cyclic"])
        self.assertNotIn("event-token-secret", self.persisted_text(run.run_id))
        event_path = self.run_directory(run.run_id) / "events.ndjson"
        for line in event_path.read_bytes().splitlines():
            self.assertLessEqual(len(line), 64 * 1024)
            json.dumps(json.loads(line), allow_nan=False)

    async def test_wait_timeout_does_not_cancel_background_execution(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def executor(session):
            started.set()
            await release.wait()
            return {"ok": True}

        run = self.manager.submit("owner-1", "chat", executor)
        await asyncio.wait_for(started.wait(), 1)
        with self.assertRaises(asyncio.TimeoutError):
            await self.manager.wait("owner-1", run.run_id, timeout=0.01)
        self.assertEqual(self.manager.get("owner-1", run.run_id).status.value, "running")
        release.set()
        self.assertEqual((await self.manager.wait("owner-1", run.run_id, timeout=1)).status.value, "succeeded")

    async def test_budget_timeout_interrupts_and_blocks_unknown_side_effect_replay(self):
        started = asyncio.Event()
        tool_calls = []
        gateway = ToolGateway()

        async def handler(arguments):
            tool_calls.append(arguments)
            started.set()
            await asyncio.Event().wait()

        gateway.register(ToolDescriptor(
            name="demo.block",
            source="builtin",
            schema={"type": "object", "properties": {}},
            handler=handler,
            risk=RiskLevel.READONLY,
            side_effect=SideEffect.UNKNOWN,
        ))
        context = PolicyContext(owner="owner-1", entry="chat")

        async def executor(session):
            await gateway.execute(
                "demo.block", {}, context, run_id=session.run_id,
                step_id="round-0", operation_id="op-timeout", recorder=session.recorder,
            )
            return {"unexpected": True}

        run = self.manager.submit(
            "owner-1", "chat", executor, budget={"timeout_seconds": 0.05},
        )
        await asyncio.wait_for(started.wait(), 1)
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "interrupted")
        self.assertEqual(finished.report["error_code"], "timeout")
        self.assertTrue(finished.report["resume_required"])
        calls = self.store.list_tool_calls(run.run_id, "owner-1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].status, ToolCallStatus.UNKNOWN)
        self.assertEqual(self.store.list_steps(run.run_id, "owner-1")[0].status.value, "unknown")
        self.assertEqual(len(tool_calls), 1)
        with self.assertRaises(StoreError):
            self.manager.resume("owner-1", run.run_id, executor)
        self.assertEqual(len(tool_calls), 1)

    async def test_handler_exception_with_unknown_side_effect_blocks_resume(self):
        tool_calls = []
        executor_calls = []
        gateway = ToolGateway()

        async def handler(arguments):
            tool_calls.append(arguments)
            raise RuntimeError("private handler failure")

        gateway.register(ToolDescriptor(
            name="demo.write",
            source="builtin",
            schema={"type": "object", "properties": {}},
            handler=handler,
            risk=RiskLevel.READONLY,
            side_effect=SideEffect.UNKNOWN,
        ))
        context = PolicyContext(owner="owner-1", entry="chat")

        async def executor(session):
            executor_calls.append(session.run_id)
            result = await gateway.execute(
                "demo.write", {}, context, run_id=session.run_id,
                step_id="round-0", operation_id="op-handler-error",
                recorder=session.recorder,
            )
            self.assertEqual(result.status, ToolResultStatus.FAILED)
            self.assertEqual(result.side_effect, SideEffect.UNKNOWN)
            await asyncio.Event().wait()

        run = self.manager.submit(
            "owner-1", "chat", executor, budget={"timeout_seconds": 0.2})
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "interrupted")
        calls = self.store.list_tool_calls(run.run_id, "owner-1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].status, ToolCallStatus.UNKNOWN)
        self.assertEqual(calls[0].result_summary["status"], "failed")
        self.assertEqual(calls[0].result_summary["side_effect"], "unknown")
        self.assertEqual(calls[0].result_summary["error_code"], "handler_error")
        self.assertNotIn("private handler failure", self.persisted_text(run.run_id))
        with self.assertRaises(StoreError):
            self.manager.resume("owner-1", run.run_id, executor)
        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(executor_calls, [run.run_id])

    async def test_shutdown_interrupts_running_work_and_is_idempotent(self):
        started = asyncio.Event()

        async def executor(session):
            started.set()
            await asyncio.Event().wait()

        run = self.manager.submit("owner-1", "chat", executor)
        await asyncio.wait_for(started.wait(), 1)
        await self.manager.shutdown()
        await self.manager.shutdown()
        finished = self.manager.get("owner-1", run.run_id)
        self.assertEqual(finished.status.value, "interrupted")
        self.assertTrue(finished.report["resume_required"])
        self.assertIn("run_interrupted", [event["type"] for event in self.manager.events("owner-1", run.run_id)])
        with self.assertRaises(RuntimeError):
            self.manager.submit("owner-1", "chat", executor)


class RunRecorderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = AgentStore(self.root)
        self.run = self.store.create_run("owner-1", "chat", run_id="record-run")
        self.recorder = RunRecorder(self.store, self.run)

    def prepare_call(self, call_id="call-1", step_id="round-2"):
        return self.recorder.prepare(
            tool_name="demo.write",
            tool_revision="2",
            arguments_hash="a" * 64,
            operation_id=f"op-{call_id}",
            step_id=step_id,
        )

    def persisted_text(self):
        return "\n".join(
            path.read_text(encoding="utf-8")
            for path in self.run_directory().rglob("*")
            if path.is_file()
        )

    def run_directory(self):
        key = hashlib.sha256(b"owner-1").hexdigest()[:16]
        return self.root / key / self.run.run_id

    def test_prepare_accepts_canvas_agent_zero_based_first_round(self):
        call_id = self.prepare_call(step_id="round-0")
        second_call_id = self.prepare_call("call-2", step_id="round-1")
        step = self.store.get_step(self.run.run_id, "round-0", "owner-1")
        second_step = self.store.get_step(self.run.run_id, "round-1", "owner-1")
        self.assertEqual((step.index, step.kind, step.input_summary), (0, "model", {"round": 0}))
        self.assertEqual((second_step.index, second_step.kind, second_step.input_summary), (1, "model", {"round": 1}))
        self.assertEqual(self.store.get_tool_call(
            self.run.run_id, call_id, "owner-1"
        ).status, ToolCallStatus.PREPARED)
        self.assertEqual(self.store.get_tool_call(
            self.run.run_id, second_call_id, "owner-1"
        ).status, ToolCallStatus.PREPARED)

    async def test_prepare_dispatch_finish_and_sensitive_result_fields(self):
        secret = "tool-result-credential-secret"
        call_id = self.prepare_call()
        step = self.store.get_step(self.run.run_id, "round-2", "owner-1")
        self.assertEqual((step.index, step.kind, step.input_summary), (2, "model", {"round": 2}))
        call = self.store.get_tool_call(self.run.run_id, call_id, "owner-1")
        self.assertEqual(call.status, ToolCallStatus.PREPARED)
        self.recorder.dispatched(call_id)
        self.assertEqual(self.store.get_tool_call(self.run.run_id, call_id, "owner-1").status, ToolCallStatus.DISPATCHED)
        with self.assertRaises(StoreError):
            self.recorder.dispatched(call_id)

        self.recorder.finish(call_id, ToolResult(
            status=ToolResultStatus.COMPLETED,
            summary="s" * 1000,
            error_code="completed",
            side_effect=SideEffect.REVERSIBLE,
            data={"token": secret, "safe": "not persisted"},
            artifacts=[{"credentials": secret}],
            usage={"api_key": secret},
            verification={"arguments": {"password": secret}},
        ))
        finished = self.store.get_tool_call(self.run.run_id, call_id, "owner-1")
        self.assertEqual(finished.status, ToolCallStatus.CONFIRMED)
        self.assertEqual(set(finished.result_summary), {"status", "summary", "error_code", "side_effect"})
        self.assertEqual(finished.result_summary["status"], "completed")
        self.assertEqual(finished.result_summary["side_effect"], "reversible")
        self.assertLessEqual(len(finished.result_summary["summary"]), 500)
        self.assertNotIn(secret, self.persisted_text())
        self.assertNotIn("not persisted", self.persisted_text())
        self.assertEqual(
            [event["type"] for event in self.store.read_events(self.run.run_id, owner="owner-1")],
            ["tool_call_prepared", "tool_call_dispatched", "tool_call_finished"],
        )
        with self.assertRaises(StoreError):
            self.recorder.finish(call_id, ToolResult())

    async def test_finish_maps_result_statuses_and_side_effects(self):
        expected = [
            (ToolResultStatus.COMPLETED, SideEffect.UNKNOWN, ToolCallStatus.CONFIRMED),
            (ToolResultStatus.FAILED, SideEffect.NONE, ToolCallStatus.FAILED),
            (ToolResultStatus.FAILED, SideEffect.UNKNOWN, ToolCallStatus.UNKNOWN),
            (ToolResultStatus.DENIED, SideEffect.NONE, ToolCallStatus.DENIED),
            (ToolResultStatus.DENIED, SideEffect.UNKNOWN, ToolCallStatus.UNKNOWN),
            (ToolResultStatus.TIMEOUT, SideEffect.UNKNOWN, ToolCallStatus.UNKNOWN),
            (ToolResultStatus.UNKNOWN, SideEffect.UNKNOWN, ToolCallStatus.UNKNOWN),
        ]
        for index, (result_status, side_effect, call_status) in enumerate(expected, start=1):
            with self.subTest(result_status=result_status.value, side_effect=side_effect.value):
                call_id = self.prepare_call(f"call-{index}", f"round-{index}")
                self.recorder.dispatched(call_id)
                self.recorder.finish(call_id, ToolResult(
                    status=result_status, side_effect=side_effect, error_code="fixture"))
                call = self.store.get_tool_call(self.run.run_id, call_id, "owner-1")
                self.assertEqual(call.status, call_status)
                self.assertEqual(call.result_summary["status"], result_status.value)
                self.assertEqual(call.result_summary["side_effect"], side_effect.value)

    async def test_dispatched_tool_cancellation_is_not_replayed_on_resume(self):
        tool_started = asyncio.Event()
        tool_calls = []
        executor_calls = []
        secret = "tool-argument-credential-secret"
        gateway = ToolGateway()

        async def handler(arguments):
            tool_calls.append(arguments)
            tool_started.set()
            await asyncio.Event().wait()

        gateway.register(ToolDescriptor(
            name="demo.block",
            source="builtin",
            schema={"type": "object", "properties": {"token": {"type": "string"}}},
            handler=handler,
            risk=RiskLevel.READONLY,
            side_effect=SideEffect.UNKNOWN,
        ))
        context = PolicyContext(owner="owner-1", entry="chat")

        async def executor(session):
            executor_calls.append(session.run_id)
            await gateway.execute(
                "demo.block",
                {"token": secret},
                context,
                run_id=session.run_id,
                step_id="round-1",
                operation_id="op-blocking",
                recorder=session.recorder,
                audit=session.emit,
            )
            return {"unexpected": True}

        run = self.manager_run(executor)
        await asyncio.wait_for(tool_started.wait(), 1)
        calls = self.store.list_tool_calls(run.run_id, "owner-1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].status, ToolCallStatus.DISPATCHED)
        self.manager.cancel("owner-1", run.run_id, reason="stop after dispatch")
        finished = await self.manager.wait("owner-1", run.run_id, timeout=1)
        self.assertEqual(finished.status.value, "cancelled")
        calls = self.store.list_tool_calls(run.run_id, "owner-1")
        self.assertEqual(calls[0].status, ToolCallStatus.UNKNOWN)
        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(executor_calls, [run.run_id])
        self.assertNotIn(secret, self.persisted_text())
        with self.assertRaises(StoreError):
            self.manager.resume("owner-1", run.run_id, executor)
        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(executor_calls, [run.run_id])

    async def recorded_builtin(self, value=None, *, name="comfy_start_test", recorder=None):
        async def invoke():
            if isinstance(value, BaseException):
                raise value
            return value

        return await canvas_agent._recorded_builtin(
            name,
            {"build_id": "build-1"},
            operation_id="op-builtin",
            step_id="round-0",
            recorder=recorder or self.recorder,
            invoke=invoke,
        )

    async def test_builtin_prepare_failure_prevents_handler_execution(self):
        with patch.object(self.recorder, "prepare", side_effect=StoreError("disk unavailable")):
            with self.assertRaises(canvas_agent.MCPError):
                await self.recorded_builtin({"status": "succeeded"})
        self.assertEqual(self.store.list_tool_calls(self.run.run_id, "owner-1"), [])

    async def test_builtin_dispatch_failure_prevents_handler_execution(self):
        with patch.object(self.recorder, "dispatched", side_effect=StoreError("disk unavailable")):
            with self.assertRaises(canvas_agent.MCPError):
                await self.recorded_builtin({"status": "succeeded"})
        calls = self.store.list_tool_calls(self.run.run_id, "owner-1")
        self.assertEqual([call.status for call in calls], [ToolCallStatus.PREPARED])

    async def test_builtin_results_persist_confirmed_failed_denied_or_unknown(self):
        expected = [
            ({"status": "succeeded"}, ToolCallStatus.CONFIRMED),
            ({"ok": False, "error": "failed"}, ToolCallStatus.UNKNOWN),
            ({"denied": True}, ToolCallStatus.DENIED),
            ({"status": "running"}, ToolCallStatus.UNKNOWN),
            ({"status": "uncertain"}, ToolCallStatus.UNKNOWN),
            ({"status": "unexpected"}, ToolCallStatus.UNKNOWN),
            (["not", "an", "object"], ToolCallStatus.UNKNOWN),
        ]
        for index, (value, expected_status) in enumerate(expected):
            with self.subTest(value=value):
                recorder = RunRecorder(self.store, self.run)
                result = await self.recorded_builtin(value, recorder=recorder)
                self.assertIs(result, value)
                calls = self.store.list_tool_calls(self.run.run_id, "owner-1")
                self.assertEqual(calls[-1].status, expected_status)

    async def test_builtin_install_staging_and_cancellation_stay_unknown(self):
        cases = [
            ("comfy_install_dependencies", {"status": "staged"}),
            ("comfy_restart_install", {"status": "restart_required"}),
            ("comfy_cancel_install", {"status": "cancelled"}),
            ("comfy_cancel_build", {"status": "cancelled"}),
        ]
        for name, value in cases:
            with self.subTest(name=name):
                recorder = RunRecorder(self.store, self.run)
                await self.recorded_builtin(value, name=name, recorder=recorder)
                call = self.store.list_tool_calls(self.run.run_id, "owner-1")[-1]
                self.assertEqual(call.status, ToolCallStatus.UNKNOWN)
                self.assertEqual(call.result_summary["error_code"], "unconfirmed_result")

    async def test_builtin_cancellation_records_unknown_and_reraises(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.recorded_builtin(asyncio.CancelledError())
        call = self.store.list_tool_calls(self.run.run_id, "owner-1")[0]
        self.assertEqual(call.status, ToolCallStatus.UNKNOWN)
        self.assertEqual(call.result_summary["error_code"], "cancelled")

    async def test_builtin_handler_exception_records_unknown(self):
        with self.assertRaises(canvas_agent.MCPError):
            await self.recorded_builtin(RuntimeError("private handler details"))
        call = self.store.list_tool_calls(self.run.run_id, "owner-1")[0]
        self.assertEqual(call.status, ToolCallStatus.UNKNOWN)
        self.assertEqual(call.result_summary["error_code"], "handler_error")
        self.assertNotIn("private handler details", self.persisted_text())

    async def test_builtin_finish_failure_leaves_dispatched_record(self):
        with patch.object(self.recorder, "finish", side_effect=StoreError("disk unavailable")):
            with self.assertRaises(canvas_agent.MCPError):
                await self.recorded_builtin({"status": "succeeded"})
        call = self.store.list_tool_calls(self.run.run_id, "owner-1")[0]
        self.assertEqual(call.status, ToolCallStatus.DISPATCHED)

    async def test_builtin_invalid_arguments_are_not_dispatched(self):
        with self.assertRaises(canvas_agent.MCPError):
            await canvas_agent._recorded_builtin(
                "comfy_start_test",
                {"invalid": float("nan")},
                operation_id="op-invalid",
                step_id="round-0",
                recorder=self.recorder,
                invoke=AsyncMock(),
            )
        self.assertEqual(self.store.list_tool_calls(self.run.run_id, "owner-1"), [])

    def manager_run(self, executor):
        manager = RunManager(self.store)
        self.manager = manager
        self.addAsyncCleanup(manager.shutdown)
        return manager.submit("owner-1", "chat", executor)


if __name__ == "__main__":
    unittest.main()
