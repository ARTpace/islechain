import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core.agent_contracts import (
    RunRecord,
    RunStatus,
    StepRecord,
    StepStatus,
    ToolCallRecord,
    ToolCallStatus,
)
from core.agent_store import AgentStore, StoreError
from core.json_store import atomic_write_json


class AgentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = AgentStore(self.root)

    def run_directory(self, run_id, owner="alice"):
        key = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        return self.root / key / run_id

    def make_run(self, run_id="run-1", owner="alice", entry="chat"):
        return self.store.create_run(owner, entry, run_id=run_id)

    def make_step(self, run_id="run-1", owner="alice", step_id="step-1"):
        return self.store.create_step(run_id, 0, "model", owner=owner, step_id=step_id)

    def make_call(self, run_id="run-1", owner="alice", step_id="step-1", call_id="call-1"):
        return self.store.record_tool_call(
            run_id, step_id, "demo.tool", "1", "args-hash", "operation-1",
            owner=owner, call_id=call_id,
        )

    def manifest_path(self, run_id="run-1", owner="alice"):
        return self.run_directory(run_id, owner) / "manifest.json"

    def write_json(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def interrupt(self, run_id, owner="alice"):
        self.store.transition_run(run_id, RunStatus.RUNNING, owner=owner)
        return self.store.transition_run(run_id, RunStatus.INTERRUPTED, owner=owner)

    def finish(self, run_id, status, owner="alice"):
        self.store.transition_run(run_id, RunStatus.RUNNING, owner=owner)
        if status == RunStatus.CANCELLED:
            self.store.transition_run(run_id, RunStatus.CANCELLING, owner=owner)
        return self.store.transition_run(run_id, status, owner=owner)

    def snapshot_files(self, directory):
        return {
            str(path.relative_to(directory)): path.read_bytes()
            for path in directory.rglob("*") if path.is_file()
        }

    def test_create_run_persists_expected_layout_and_defaults(self):
        run = self.store.create_run(
            "alice", "chat", target={"canvas": "c1"},
            config_snapshot={"model": "fake"}, budget={"rounds": 2},
            idempotency_key="request-1", run_id="run-1",
        )
        directory = self.run_directory(run.run_id)
        self.assertTrue((directory / "run.json").is_file())
        self.assertTrue((directory / "steps").is_dir())
        self.assertTrue((directory / "tool-calls").is_dir())
        self.assertFalse((directory / "events.ndjson").exists())
        self.assertEqual(run.status, RunStatus.QUEUED)
        self.assertGreater(run.created_at, 0)
        self.assertEqual(run.updated_at, run.created_at)

        run_bytes = (directory / "run.json").read_bytes()
        manifest_path = directory / "manifest.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(set(manifest), {
            "schema_version", "run_id", "owner", "entry", "request_fingerprint",
            "status", "run_hash", "created_at", "updated_at", "published_at",
        })
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["run_id"], run.run_id)
        self.assertEqual(manifest["owner"], "alice")
        self.assertEqual(manifest["entry"], "chat")
        self.assertEqual(manifest["status"], "queued")
        self.assertEqual(manifest["run_hash"], hashlib.sha256(run_bytes).hexdigest())
        self.assertEqual(manifest["created_at"], run.created_at)
        self.assertEqual(manifest["updated_at"], run.updated_at)
        expected_fingerprint = hashlib.sha256(json.dumps(
            ["chat", {"canvas": "c1"}, {"model": "fake"}, {"rounds": 2}],
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")).hexdigest()
        self.assertEqual(manifest["request_fingerprint"], expected_fingerprint)
        self.assertGreaterEqual(manifest["published_at"], run.created_at)
        self.assertEqual(self.store.get_manifest(run.run_id, "alice").run_hash,
                         manifest["run_hash"])

        reopened = AgentStore(self.root).get_run(run.run_id, owner="alice")
        self.assertEqual(reopened, run)
        self.assertIsNone(self.store.get_run("missing", owner="alice"))
        with self.assertRaises(StoreError):
            self.store.create_run("", "chat")

    def test_idempotency_is_owner_scoped_and_compares_request(self):
        first = self.store.create_run(
            "alice", "chat", target={"a": 1, "b": 2},
            config_snapshot={"x": 1}, budget={"rounds": 2},
            idempotency_key="same", run_id="run-1",
        )
        self.store.transition_run(first.run_id, RunStatus.RUNNING, owner="alice")
        duplicate = self.store.create_run(
            "alice", "chat", target={"b": 2, "a": 1},
            config_snapshot={"x": 1}, budget={"rounds": 2},
            idempotency_key="same", run_id="ignored-run-id",
        )
        self.assertEqual(duplicate.run_id, first.run_id)
        self.assertEqual(duplicate.status, RunStatus.RUNNING)
        self.assertEqual(len(list(self.run_directory(first.run_id).parent.iterdir())), 1)

        with self.assertRaises(StoreError):
            self.store.create_run(
                "alice", "chat", target={"a": 9}, config_snapshot={"x": 1},
                budget={"rounds": 2}, idempotency_key="same",
            )
        other_owner = self.store.create_run(
            "bob", "chat", target={"a": 1, "b": 2},
            config_snapshot={"x": 1}, budget={"rounds": 2}, idempotency_key="same",
        )
        self.assertNotEqual(other_owner.run_id, first.run_id)
        self.assertEqual(other_owner.owner, "bob")

    def test_owner_isolation_and_ambiguous_unscoped_lookup(self):
        alice = self.make_run(owner="alice")
        bob = self.make_run(owner="bob")
        self.assertEqual(alice.run_id, bob.run_id)
        self.assertEqual(self.store.get_run(alice.run_id, owner="alice").owner, "alice")
        self.assertEqual(self.store.get_run(bob.run_id, owner="bob").owner, "bob")
        self.assertIsNone(self.store.get_run(alice.run_id, owner="carol"))
        with self.assertRaises(StoreError):
            self.store.get_run(alice.run_id)

        alice_step = self.make_step(owner="alice")
        bob_step = self.make_step(owner="bob")
        self.assertEqual(self.store.get_step(alice.run_id, alice_step.step_id, "alice").run_id, alice.run_id)
        self.assertEqual(self.store.get_step(bob.run_id, bob_step.step_id, "bob").run_id, bob.run_id)
        self.assertIsNone(self.store.get_step(alice.run_id, alice_step.step_id, "carol"))
        self.assertEqual(len(self.store.list_steps(alice.run_id, owner="alice")), 1)
        self.assertEqual(len(self.store.list_steps(alice.run_id, owner="bob")), 1)

    def test_transition_run_enforces_contract_state_machine(self):
        run = self.make_run()
        with self.assertRaises(StoreError):
            self.store.transition_run(run.run_id, RunStatus.SUCCEEDED, owner="alice")
        self.assertEqual(self.store.get_run(run.run_id, "alice").status, RunStatus.QUEUED)

        self.store.transition_run(run.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.WAITING_INPUT, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.QUEUED, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.WAITING_APPROVAL, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.QUEUED, owner="alice")
        self.store.transition_run(run.run_id, RunStatus.RUNNING, owner="alice")
        cancelled = self.store.transition_run(
            run.run_id, RunStatus.CANCELLING, owner="alice", cancel_reason="user stop",
        )
        self.assertEqual(cancelled.cancel_reason, "user stop")
        self.store.transition_run(run.run_id, RunStatus.CANCELLED, owner="alice")
        with self.assertRaises(StoreError):
            self.store.transition_run(run.run_id, RunStatus.RUNNING, owner="alice")

        interrupted = self.make_run("run-2")
        self.store.transition_run(interrupted.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(interrupted.run_id, RunStatus.INTERRUPTED, owner="alice")
        resumed = self.store.transition_run(interrupted.run_id, RunStatus.QUEUED, owner="alice")
        self.assertEqual(resumed.status, RunStatus.QUEUED)

    def test_steps_and_tool_calls_round_trip_and_save(self):
        self.make_run()
        second = self.store.create_step("run-1", 2, "verify", owner="alice", step_id="step-2")
        first = self.make_step()
        self.assertEqual([step.step_id for step in self.store.list_steps("run-1", "alice")],
                         [first.step_id, second.step_id])
        with self.assertRaises(StoreError):
            self.make_step()

        first.status = StepStatus.COMPLETED
        first.output_summary = {"ok": True}
        first.retry_count = 1
        self.store.save_step(first, owner="alice")
        loaded = AgentStore(self.root).get_step("run-1", first.step_id, "alice")
        self.assertEqual(loaded.status, StepStatus.COMPLETED)
        self.assertEqual(loaded.output_summary, {"ok": True})
        self.assertEqual(loaded.retry_count, 1)

        call = self.make_call()
        self.assertEqual(call.status, ToolCallStatus.PREPARED)
        call.status = ToolCallStatus.DISPATCHED
        self.store.save_tool_call(call, owner="alice")
        call.status = ToolCallStatus.CONFIRMED
        call.result_summary = {"result": "ok"}
        self.store.save_tool_call(call, owner="alice")
        loaded_call = AgentStore(self.root).get_tool_call("run-1", call.call_id, "alice")
        self.assertEqual(loaded_call.status, ToolCallStatus.CONFIRMED)
        self.assertEqual(loaded_call.result_summary, {"result": "ok"})
        self.assertIsNone(self.store.get_tool_call("run-1", call.call_id, "bob"))
        with self.assertRaises(StoreError):
            self.make_call()

    def test_event_cursor_pagination_and_bounded_payload(self):
        self.make_run()
        self.assertEqual(self.store.read_events("run-1", owner="alice"), [])
        self.assertEqual(self.store.append_event("run-1", "started", {"n": 1}, "alice"), 1)
        self.assertEqual(self.store.append_event("run-1", "progress", {"n": 2}, "alice"), 2)
        self.assertEqual(self.store.append_event("run-1", "finished", {"n": 3}, "alice"), 3)

        events = AgentStore(self.root).read_events("run-1", owner="alice")
        self.assertEqual([event["cursor"] for event in events], [1, 2, 3])
        self.assertEqual([event["type"] for event in events], ["started", "progress", "finished"])
        page = self.store.read_events("run-1", after=1, limit=1, owner="alice")
        self.assertEqual([event["cursor"] for event in page], [2])
        self.assertEqual(self.store.read_events("run-1", after=3, owner="alice"), [])
        self.assertEqual(self.store.read_events("run-1", limit=0, owner="alice"), [])
        with self.assertRaises(StoreError):
            self.store.read_events("run-1", owner="bob")

        path = self.run_directory("run-1") / "events.ndjson"
        before = path.read_bytes()
        with self.assertRaises(StoreError):
            self.store.append_event("run-1", "too-big", {"data": "x" * (70 * 1024)}, "alice")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.store.append_event("run-1", "next", {}, "alice"), 4)

    def test_recover_interrupted_marks_runs_and_dispatched_calls(self):
        queued = self.make_run("queued")
        running = self.make_run("running")
        cancelling = self.make_run("cancelling")
        succeeded = self.make_run("succeeded")
        other = self.make_run("other", owner="bob")
        self.store.transition_run(running.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(cancelling.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(cancelling.run_id, RunStatus.CANCELLING, owner="alice")
        self.store.transition_run(succeeded.run_id, RunStatus.RUNNING, owner="alice")
        self.store.transition_run(succeeded.run_id, RunStatus.SUCCEEDED, owner="alice")
        self.store.transition_run(other.run_id, RunStatus.RUNNING, owner="bob")
        self.make_step(running.run_id)
        dispatched = self.make_call(running.run_id)
        dispatched.status = ToolCallStatus.DISPATCHED
        self.store.save_tool_call(dispatched, owner="alice")
        prepared = self.store.record_tool_call(
            running.run_id, "step-1", "demo.tool", "1", "hash", "operation-2",
            owner="alice", call_id="call-2",
        )
        confirmed = self.store.record_tool_call(
            running.run_id, "step-1", "demo.tool", "1", "hash", "operation-3",
            owner="alice", call_id="call-3", status=ToolCallStatus.CONFIRMED,
        )

        recovered = self.store.recover_interrupted(owner="alice")
        self.assertEqual({run.run_id for run in recovered}, {"queued", "running", "cancelling"})
        self.assertEqual(self.store.get_run("queued", "alice").status, RunStatus.INTERRUPTED)
        self.assertEqual(self.store.get_run("running", "alice").status, RunStatus.INTERRUPTED)
        self.assertEqual(self.store.get_run("cancelling", "alice").status, RunStatus.CANCELLED)
        self.assertEqual(self.store.get_run("succeeded", "alice").status, RunStatus.SUCCEEDED)
        self.assertEqual(self.store.get_run("other", "bob").status, RunStatus.RUNNING)
        self.assertEqual(self.store.get_tool_call("running", dispatched.call_id, "alice").status,
                         ToolCallStatus.UNKNOWN)
        self.assertEqual(self.store.get_tool_call("running", prepared.call_id, "alice").status,
                         ToolCallStatus.PREPARED)
        self.assertEqual(self.store.get_tool_call("running", confirmed.call_id, "alice").status,
                         ToolCallStatus.CONFIRMED)
        self.assertEqual(self.store.recover_interrupted(owner="alice"), [])

        self.store.recover_interrupted()
        self.assertEqual(self.store.get_run("other", "bob").status, RunStatus.INTERRUPTED)

    def test_corrupt_run_json_fails_closed_and_is_not_overwritten(self):
        run = self.make_run()
        path = self.run_directory(run.run_id) / "run.json"
        path.write_text('{"run_id":', encoding="utf-8")
        before = path.read_bytes()
        with self.assertRaises(StoreError):
            self.store.get_run(run.run_id, owner="alice")
        with self.assertRaises(StoreError):
            self.store.save_run(run)
        self.assertEqual(path.read_bytes(), before)

    def test_missing_run_json_fails_closed_for_existing_directory(self):
        run = self.make_run()
        (self.run_directory(run.run_id) / "run.json").unlink()
        with self.assertRaises(StoreError):
            self.store.get_run(run.run_id, owner="alice")
        with self.assertRaises(StoreError):
            self.store.get_run(run.run_id)
        self.assertIsNone(self.store.get_run("missing", owner="alice"))

    def test_save_rejects_invalid_step_and_tool_call_fields(self):
        self.make_run()
        step = self.make_step()
        step.updated_at = float("nan")
        with self.assertRaises(StoreError):
            self.store.save_step(step, owner="alice")
        call = self.make_call()
        call.updated_at = -1
        with self.assertRaises(StoreError):
            self.store.save_tool_call(call, owner="alice")

    def test_corrupt_step_and_tool_call_json_fail_closed(self):
        self.make_run()
        step = self.make_step()
        step_path = self.run_directory("run-1") / "steps" / f"{step.step_id}.json"
        step_path.write_text("not-json", encoding="utf-8")
        before = step_path.read_bytes()
        with self.assertRaises(StoreError):
            self.store.get_step("run-1", step.step_id, "alice")
        with self.assertRaises(StoreError):
            self.store.list_steps("run-1", "alice")
        with self.assertRaises(StoreError):
            self.store.save_step(step, owner="alice")
        self.assertEqual(step_path.read_bytes(), before)

        step_path.write_text(json.dumps(step.to_dict()), encoding="utf-8")
        call = self.make_call()
        call_path = self.run_directory("run-1") / "tool-calls" / f"{call.call_id}.json"
        call_path.write_text("[]", encoding="utf-8")
        before = call_path.read_bytes()
        with self.assertRaises(StoreError):
            self.store.get_tool_call("run-1", call.call_id, "alice")
        with self.assertRaises(StoreError):
            self.store.save_tool_call(call, owner="alice")
        self.assertEqual(call_path.read_bytes(), before)

    def test_corrupt_event_json_fails_closed_and_is_not_appended(self):
        self.make_run()
        self.store.append_event("run-1", "started", {}, "alice")
        path = self.run_directory("run-1") / "events.ndjson"
        with path.open("a", encoding="utf-8") as stream:
            stream.write('{"cursor":2\n')
        before = path.read_bytes()
        with self.assertRaises(StoreError):
            self.store.read_events("run-1", owner="alice")
        with self.assertRaises(StoreError):
            self.store.append_event("run-1", "next", {}, "alice")
        self.assertEqual(path.read_bytes(), before)

    def test_record_identity_mismatch_is_corruption(self):
        run = self.make_run()
        path = self.run_directory(run.run_id) / "run.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        value["run_id"] = "other-run"
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(StoreError):
            self.store.get_run(run.run_id, owner="alice")

    def test_all_identifier_entry_points_reject_path_traversal(self):
        self.make_run()
        self.make_step()
        self.make_call()
        invalid_ids = ["../escape", "..\\escape", "/absolute", "a/b", "a\\b", "a.b", "", "a" * 129]
        for invalid in invalid_ids:
            with self.subTest(invalid=invalid):
                with self.assertRaises(StoreError):
                    self.store.create_run("alice", "chat", run_id=invalid)
                with self.assertRaises(StoreError):
                    self.store.get_run(invalid, owner="alice")
                with self.assertRaises(StoreError):
                    self.store.transition_run(invalid, RunStatus.RUNNING, owner="alice")
                with self.assertRaises(StoreError):
                    self.store.create_step(invalid, 0, "model", owner="alice")
                with self.assertRaises(StoreError):
                    self.store.create_step("run-1", 0, "model", owner="alice", step_id=invalid)
                with self.assertRaises(StoreError):
                    self.store.get_step("run-1", invalid, owner="alice")
                with self.assertRaises(StoreError):
                    self.store.record_tool_call(
                        "run-1", "step-1", "tool", "1", "hash", invalid, owner="alice",
                    )
                with self.assertRaises(StoreError):
                    self.store.record_tool_call(
                        "run-1", "step-1", "tool", "1", "hash", "operation", owner="alice", call_id=invalid,
                    )
                with self.assertRaises(StoreError):
                    self.store.get_tool_call("run-1", invalid, owner="alice")
                with self.assertRaises(StoreError):
                    self.store.append_event(invalid, "progress", {}, owner="alice")
                with self.assertRaises(StoreError):
                    self.store.read_events(invalid, owner="alice")

        with self.assertRaises(StoreError):
            self.store.save_run(RunRecord(run_id="../escape", owner="alice", entry="chat"))
        with self.assertRaises(StoreError):
            self.store.save_step(StepRecord(step_id="../escape", run_id="run-1", index=0, kind="model"))
        with self.assertRaises(StoreError):
            self.store.save_tool_call(ToolCallRecord(
                call_id="call-2", run_id="run-1", step_id="step-1", tool_name="tool",
                tool_revision="1", arguments_hash="hash", operation_id="../escape",
            ))
        self.assertFalse((self.root / "escape").exists())

    def test_manifest_publish_crash_window_is_atomic_and_recoverable(self):
        writes = []
        real_write = atomic_write_json

        def fail_manifest(path, value, **kwargs):
            writes.append(Path(path).name)
            if Path(path).name == "manifest.json":
                raise OSError("simulated crash before manifest publish")
            return real_write(path, value, **kwargs)

        with patch("core.agent_store.atomic_write_json", side_effect=fail_manifest):
            with self.assertRaises(StoreError):
                self.store.create_run(
                    "alice", "chat", target={"canvas": "c1"},
                    idempotency_key="crash-key", run_id="run-1",
                )
        self.assertEqual(writes, ["run.json", "manifest.json"])
        directory = self.run_directory("run-1")
        run_bytes = (directory / "run.json").read_bytes()
        self.assertEqual(json.loads(run_bytes)["run_id"], "run-1")
        self.assertTrue((directory / "steps").is_dir())
        self.assertTrue((directory / "tool-calls").is_dir())
        self.assertFalse((directory / "manifest.json").exists())
        self.assertIsNone(self.store.get_manifest("run-1", "alice"))
        with self.assertRaises(StoreError):
            self.store.get_run("run-1", "alice")

        recovered = self.store.create_run(
            "alice", "chat", target={"canvas": "c1"},
            idempotency_key="crash-key", run_id="ignored-run-id",
        )
        self.assertEqual(recovered.run_id, "run-1")
        self.assertEqual((directory / "run.json").read_bytes(), run_bytes)
        self.assertEqual(self.store.get_manifest("run-1", "alice").run_hash,
                         hashlib.sha256(run_bytes).hexdigest())
        self.assertEqual(len(list(directory.parent.iterdir())), 1)

    def test_missing_manifest_fails_closed_without_auto_repair(self):
        run = self.make_run()
        self.make_step()
        self.make_call()
        self.store.append_event("run-1", "started", {}, "alice")
        directory = self.run_directory("run-1")
        self.manifest_path().unlink()
        before = self.snapshot_files(directory)

        self.assertIsNone(self.store.get_manifest("run-1", "alice"))
        operations = (
            lambda: self.store.get_run("run-1", "alice"),
            lambda: self.store.save_run(run),
            lambda: self.store.transition_run("run-1", RunStatus.RUNNING, "alice"),
            lambda: self.store.list_runs("alice"),
            lambda: self.store.validate_run("run-1", "alice"),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                with self.assertRaises(StoreError):
                    operation()
                self.assertEqual(self.snapshot_files(directory), before)
        self.assertFalse(self.manifest_path().exists())

        repaired = self.store.validate_run("run-1", "alice", repair_manifest=True)
        self.assertEqual(repaired, run)
        self.assertTrue(self.manifest_path().is_file())
        self.assertEqual(self.store.get_run("run-1", "alice"), run)

    def test_corrupt_or_mismatched_manifest_is_never_repaired(self):
        def corrupt_json(value):
            return None

        def set_field(field, field_value):
            def change(value):
                value[field] = field_value
                return value
            return change

        cases = (
            ("corrupt-json", corrupt_json),
            ("schema", set_field("schema_version", 2)),
            ("bool-schema", set_field("schema_version", True)),
            ("run-id", set_field("run_id", "other-run")),
            ("owner", set_field("owner", "bob")),
            ("entry", set_field("entry", "other-entry")),
            ("fingerprint", set_field("request_fingerprint", "0" * 64)),
            ("status", set_field("status", "invalid")),
        )
        for index, (name, change) in enumerate(cases):
            with self.subTest(case=name):
                run_id = f"run-{index}"
                run = self.make_run(run_id)
                path = self.manifest_path(run_id)
                if change is corrupt_json:
                    path.write_text("{", encoding="utf-8")
                else:
                    self.write_json(path, change(json.loads(path.read_text(encoding="utf-8"))))
                before = path.read_bytes()
                for operation in (
                    lambda: self.store.get_run(run_id, "alice"),
                    lambda: self.store.save_run(run),
                    lambda: self.store.get_manifest(run_id, "alice"),
                    lambda: self.store.validate_run(run_id, "alice", repair_manifest=True),
                ):
                    with self.assertRaises(StoreError):
                        operation()
                    self.assertEqual(path.read_bytes(), before)

    def test_stale_manifest_requires_explicit_full_repair(self):
        run = self.make_run("hash-stale")
        self.make_step("hash-stale")
        self.make_call("hash-stale")
        self.store.append_event("hash-stale", "started", {}, "alice")
        directory = self.run_directory("hash-stale")
        run_path = directory / "run.json"
        with run_path.open("ab") as stream:
            stream.write(b"\n")
        before = self.snapshot_files(directory)
        for operation in (
            lambda: self.store.get_run("hash-stale", "alice"),
            lambda: self.store.save_run(run),
            lambda: self.store.validate_run("hash-stale", "alice"),
        ):
            with self.assertRaises(StoreError):
                operation()
            self.assertEqual(self.snapshot_files(directory), before)

        self.store.validate_run("hash-stale", "alice", repair_manifest=True)
        raw = run_path.read_bytes()
        self.assertEqual(self.store.get_manifest("hash-stale", "alice").run_hash,
                         hashlib.sha256(raw).hexdigest())
        self.store.transition_run("hash-stale", RunStatus.RUNNING, "alice")
        self.assertEqual(self.store.get_manifest("hash-stale", "alice").status,
                         RunStatus.RUNNING)

        status_run = self.make_run("status-stale")
        status_path = self.run_directory("status-stale") / "run.json"
        value = json.loads(status_path.read_text(encoding="utf-8"))
        value["status"] = "running"
        value["updated_at"] += 1
        self.write_json(status_path, value)
        with self.assertRaises(StoreError):
            self.store.get_run("status-stale", "alice")
        repaired = self.store.validate_run("status-stale", "alice", repair_manifest=True)
        self.assertEqual(repaired.status, RunStatus.RUNNING)
        self.assertEqual(self.store.get_manifest("status-stale", "alice").status,
                         RunStatus.RUNNING)

    def test_repair_manifest_requires_all_records_and_events_to_validate(self):
        def corrupt_step(directory):
            (directory / "steps" / "step-1.json").write_text("not-json", encoding="utf-8")

        def step_identity(directory):
            path = directory / "steps" / "step-1.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["run_id"] = "other-run"
            self.write_json(path, value)

        def corrupt_call(directory):
            (directory / "tool-calls" / "call-1.json").write_text("[]", encoding="utf-8")

        def call_identity(directory):
            path = directory / "tool-calls" / "call-1.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["call_id"] = "other-call"
            self.write_json(path, value)

        def missing_step(directory):
            path = directory / "tool-calls" / "call-1.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            value["step_id"] = "missing-step"
            self.write_json(path, value)

        def event_gap(directory):
            (directory / "events.ndjson").write_text(
                '{"cursor":1,"run_id":"run-1"}\n'
                '{"cursor":3,"run_id":"run-1"}\n', encoding="utf-8",
            )

        def missing_directory(directory):
            shutil.rmtree(directory / "steps")

        cases = (corrupt_step, step_identity, corrupt_call, call_identity,
                 missing_step, event_gap, missing_directory)
        for index, mutate in enumerate(cases):
            owner = f"owner-{index}"
            with self.subTest(case=mutate.__name__):
                self.make_run(owner=owner)
                self.make_step(owner=owner)
                self.make_call(owner=owner)
                self.store.append_event("run-1", "started", {}, owner)
                directory = self.run_directory("run-1", owner)
                self.manifest_path(owner=owner).unlink()
                mutate(directory)
                before = self.snapshot_files(directory)
                with self.assertRaises(StoreError):
                    self.store.validate_run("run-1", owner, repair_manifest=True)
                with self.assertRaises(StoreError):
                    self.store.recover_interrupted(owner)
                self.assertEqual(self.snapshot_files(directory), before)
                self.assertFalse(self.manifest_path(owner=owner).exists())

    def test_idempotent_create_repairs_crash_gap_without_replaying_records(self):
        request = {
            "entry": "chat", "target": {"canvas": "c1"},
            "config_snapshot": {"model": "fake"}, "budget": {"rounds": 2},
        }
        run = self.store.create_run(
            "alice", idempotency_key="same-request", run_id="run-1", **request,
        )
        self.make_step()
        call = self.make_call()
        call.status = ToolCallStatus.DISPATCHED
        self.store.save_tool_call(call, owner="alice")
        self.store.append_event("run-1", "dispatched", {"call_id": call.call_id}, "alice")
        directory = self.run_directory("run-1")
        self.manifest_path().unlink()
        before = self.snapshot_files(directory)

        with self.assertRaises(StoreError):
            self.store.create_run(
                "alice", entry="chat", target={"canvas": "other"},
                config_snapshot={"model": "fake"}, budget={"rounds": 2},
                idempotency_key="same-request", run_id="run-2",
            )
        self.assertFalse(self.manifest_path().exists())
        duplicate = self.store.create_run(
            "alice", idempotency_key="same-request", run_id="run-2", **request,
        )
        self.assertEqual(duplicate, run)
        self.assertEqual(len(list(directory.parent.iterdir())), 1)
        self.assertEqual(self.store.list_steps("run-1", "alice")[0].step_id, "step-1")
        loaded_call = self.store.list_tool_calls("run-1", "alice")[0]
        self.assertEqual(loaded_call.status, ToolCallStatus.DISPATCHED)
        expected_events = [
            json.loads(line)
            for line in (directory / "events.ndjson").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(self.store.read_events("run-1", owner="alice"), expected_events)
        after = self.snapshot_files(directory)
        for name, content in before.items():
            self.assertEqual(after[name], content)
        self.assertTrue(self.manifest_path().is_file())

    def test_recover_interrupted_repairs_verified_gap_and_stops_on_corruption(self):
        self.make_run("queued")
        self.make_step("queued")
        call = self.make_call("queued")
        call.status = ToolCallStatus.DISPATCHED
        self.store.save_tool_call(call, owner="alice")
        self.store.append_event("queued", "dispatched", {}, "alice")
        self.manifest_path("queued").unlink()

        recovered = self.store.recover_interrupted("alice")
        self.assertEqual([run.run_id for run in recovered], ["queued"])
        self.assertEqual(self.store.get_run("queued", "alice").status, RunStatus.INTERRUPTED)
        self.assertEqual(self.store.get_tool_call("queued", "call-1", "alice").status,
                         ToolCallStatus.UNKNOWN)
        self.assertEqual(self.store.get_manifest("queued", "alice").status, RunStatus.INTERRUPTED)

        self.make_run("run-1", owner="bob")
        self.make_step(owner="bob")
        self.store.transition_run("run-1", RunStatus.RUNNING, owner="bob")
        directory = self.run_directory("run-1", "bob")
        (directory / "steps" / "step-1.json").write_text("broken", encoding="utf-8")
        self.manifest_path(owner="bob").unlink()
        before = self.snapshot_files(directory)
        with self.assertRaises(StoreError):
            self.store.recover_interrupted("bob")
        self.assertEqual(self.snapshot_files(directory), before)
        self.assertFalse(self.manifest_path(owner="bob").exists())

    def test_list_runs_and_tool_calls_have_stable_order_and_filters(self):
        with patch("core.agent_store.time.time", return_value=10):
            self.make_run("run-b")
        with patch("core.agent_store.time.time", return_value=20):
            self.make_run("run-a")
            self.make_run("run-c")
        with patch("core.agent_store.time.time", return_value=30):
            self.make_run("run-bob", owner="bob")
        self.store.transition_run("run-a", RunStatus.RUNNING, "alice")

        self.assertEqual([run.run_id for run in self.store.list_runs("alice")],
                         ["run-a", "run-c", "run-b"])
        self.assertEqual([run.run_id for run in self.store.list_runs("alice", limit=2)],
                         ["run-a", "run-c"])
        self.assertEqual([run.run_id for run in self.store.list_runs(
            "alice", statuses=["running"],
        )], ["run-a"])
        self.assertEqual(self.store.list_runs("alice", statuses=[]), [])
        for limit in (0, 201, True, 1.5):
            with self.subTest(limit=limit):
                with self.assertRaises(StoreError):
                    self.store.list_runs("alice", limit=limit)
        for owner in (None, ""):
            with self.assertRaises(StoreError):
                self.store.list_runs(owner)

        self.make_step("run-a")
        with patch("core.agent_store.time.time", return_value=5):
            self.make_call("run-a", call_id="call-b")
            self.make_call("run-a", call_id="call-a")
        with patch("core.agent_store.time.time", return_value=1):
            self.make_call("run-a", call_id="call-c")
        self.assertEqual([call.call_id for call in self.store.list_tool_calls("run-a", "alice")],
                         ["call-c", "call-a", "call-b"])
        self.assertEqual(self.store.list_tool_calls("run-a", "bob"), [])
        with self.assertRaises(StoreError):
            self.store.list_tool_calls("run-a", None)

    def test_assert_resumable_blocks_unknown_dispatched_and_running_steps(self):
        clean = self.make_run("clean")
        self.interrupt("clean")
        self.assertEqual(self.store.assert_resumable("clean", "alice").status,
                         RunStatus.INTERRUPTED)
        self.assertEqual(self.store.transition_run("clean", RunStatus.QUEUED, "alice").status,
                         RunStatus.QUEUED)
        with self.assertRaises(StoreError):
            self.store.assert_resumable("clean", "alice")

        for index, status in enumerate((ToolCallStatus.DISPATCHED, ToolCallStatus.UNKNOWN)):
            run_id = f"call-{index}"
            with self.subTest(status=status):
                self.make_run(run_id)
                self.make_step(run_id)
                call = self.make_call(run_id)
                call.status = status
                self.store.save_tool_call(call, owner="alice")
                self.interrupt(run_id)
                with self.assertRaises(StoreError):
                    self.store.assert_resumable(run_id, "alice")
                self.assertEqual(self.store.get_tool_call(run_id, call.call_id, "alice").status,
                                 status)

        self.make_run("running-step")
        step = self.make_step("running-step")
        step.status = StepStatus.RUNNING
        self.store.save_step(step, owner="alice")
        self.interrupt("running-step")
        with self.assertRaises(StoreError):
            self.store.assert_resumable("running-step", "alice")

        self.make_run("bad-manifest")
        self.interrupt("bad-manifest")
        self.manifest_path("bad-manifest").write_text("broken", encoding="utf-8")
        with self.assertRaises(StoreError):
            self.store.assert_resumable("bad-manifest", "alice")

    def test_assert_resumable_rejects_legacy_failures_with_unknown_side_effects(self):
        for status in (ToolCallStatus.FAILED, ToolCallStatus.DENIED):
            for index, summary in enumerate(({}, {"side_effect": "unknown"},
                                             {"side_effect": "reversible"})):
                run_id = f"legacy-{status.value}-{index}"
                with self.subTest(status=status, summary=summary):
                    self.make_run(run_id)
                    self.make_step(run_id)
                    call = self.make_call(run_id)
                    call.status = status
                    call.result_summary = summary
                    self.store.save_tool_call(call, owner="alice")
                    self.interrupt(run_id)
                    before = self.snapshot_files(self.run_directory(run_id))
                    with self.assertRaises(StoreError):
                        self.store.assert_resumable(run_id, "alice")
                    self.assertEqual(self.snapshot_files(self.run_directory(run_id)), before)

            run_id = f"safe-{status.value}"
            self.make_run(run_id)
            self.make_step(run_id)
            call = self.make_call(run_id)
            call.status = status
            call.result_summary = {"side_effect": "none"}
            self.store.save_tool_call(call, owner="alice")
            self.interrupt(run_id)
            self.assertEqual(self.store.assert_resumable(run_id, "alice").status,
                             RunStatus.INTERRUPTED)

    def test_prune_dry_run_boundary_terminal_protection_and_owner_isolation(self):
        active = {
            "queued": RunStatus.QUEUED,
            "running": RunStatus.RUNNING,
            "waiting-input": RunStatus.WAITING_INPUT,
            "waiting-approval": RunStatus.WAITING_APPROVAL,
            "cancelling": RunStatus.CANCELLING,
            "interrupted": RunStatus.INTERRUPTED,
        }
        terminal = {
            "succeeded": RunStatus.SUCCEEDED,
            "failed": RunStatus.FAILED,
            "cancelled": RunStatus.CANCELLED,
        }
        for run_id in (*active, *terminal):
            with patch("core.agent_store.time.time", return_value=1):
                self.make_run(run_id)
        for run_id, status in active.items():
            if status == RunStatus.QUEUED:
                continue
            self.store.transition_run(run_id, RunStatus.RUNNING, "alice")
            if status in {RunStatus.WAITING_INPUT, RunStatus.WAITING_APPROVAL,
                          RunStatus.CANCELLING, RunStatus.INTERRUPTED}:
                self.store.transition_run(run_id, status, "alice")
        for run_id, status in terminal.items():
            self.finish(run_id, status)
        with patch("core.agent_store.time.time", return_value=2):
            boundary = self.make_run("boundary")
        self.finish("boundary", RunStatus.SUCCEEDED)
        with patch("core.agent_store.time.time", return_value=1):
            self.make_run("other-owner", owner="bob")
        self.finish("other-owner", RunStatus.SUCCEEDED, owner="bob")

        self.assertEqual(
            {run.run_id for run in self.store.list_expired_runs("alice", before=2)},
            set(active) | set(terminal),
        )
        expected = sorted(terminal)
        self.assertEqual(self.store.prune_runs("alice", before=2), expected)
        self.assertEqual(self.store.prune_runs(
            "alice", before=2, statuses=[RunStatus.QUEUED, RunStatus.SUCCEEDED],
        ), ["succeeded"])
        for run_id in (*active, *terminal, "boundary"):
            self.assertTrue(self.run_directory(run_id).exists())

        self.assertEqual(self.store.prune_runs("alice", before=2, dry_run=False), expected)
        for run_id in terminal:
            self.assertFalse(self.run_directory(run_id).exists())
            self.assertIsNone(self.store.get_run(run_id, "alice"))
        for run_id in (*active, "boundary"):
            self.assertTrue(self.run_directory(run_id).exists())
        self.assertTrue(self.run_directory("other-owner", "bob").exists())
        with self.assertRaises(StoreError):
            self.store.prune_runs("alice", before=True)

    def test_prune_revalidates_manifest_and_rejects_paths_outside_root(self):
        with patch("core.agent_store.time.time", return_value=1):
            run = self.make_run("corrupt-terminal")
        self.finish("corrupt-terminal", RunStatus.SUCCEEDED)
        directory = self.run_directory("corrupt-terminal")
        self.manifest_path("corrupt-terminal").write_text("broken", encoding="utf-8")
        before = self.snapshot_files(directory)
        with patch.object(self.store, "list_expired_runs", return_value=[run]):
            with self.assertRaises(StoreError):
                self.store.prune_runs("alice", before=2, dry_run=False)
        self.assertEqual(self.snapshot_files(directory), before)

        path_run = self.make_run("path-run")
        self.finish("path-run", RunStatus.SUCCEEDED)
        outside_temporary = TemporaryDirectory()
        self.addCleanup(outside_temporary.cleanup)
        outside = Path(outside_temporary.name) / "path-run"
        shutil.copytree(self.run_directory("path-run"), outside)
        outside_before = self.snapshot_files(outside)
        with patch.object(self.store, "_run_directories", return_value=[outside]):
            with self.assertRaises(StoreError):
                self.store.prune_runs(
                    "alice", before=path_run.created_at + 1, dry_run=False,
                )
        self.assertEqual(self.snapshot_files(outside), outside_before)
        self.assertTrue(self.run_directory("path-run").exists())


if __name__ == "__main__":
    unittest.main()
