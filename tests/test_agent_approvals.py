import hashlib
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.agent_approvals import ApprovalError, ApprovalStore
from core.agent_contracts import Approval, RiskLevel
from core.agent_store import AgentStore


class ApprovalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.runs = AgentStore(self.root)
        self.approvals = ApprovalStore(self.root)
        self.owner = "alice"
        self.run_id = "run-1"
        self.runs.create_run(self.owner, "test", run_id=self.run_id)

    def make_run(self, run_id, owner=None):
        return self.runs.create_run(owner or self.owner, "test", run_id=run_id)

    def make_approval(self, **overrides) -> Approval:
        values = {
            "approval_id": "approval-1",
            "run_id": self.run_id,
            "step_id": "step-1",
            "owner": self.owner,
            "tool_name": "mcp.fixture.write",
            "tool_revision": "1",
            "arguments_hash": "a" * 64,
            "risk": RiskLevel.MUTATING,
            "expires_at": time.time() + 60,
            "granted": True,
            "remember": False,
            "consumed": False,
            "created_at": 10.0,
            "decided_at": 11.0,
            "consumed_at": 0.0,
        }
        values.update(overrides)
        return Approval(**values)

    def run_directory(self, run_id, owner=None):
        owner = owner or self.owner
        key = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        return self.root / key / run_id

    def approval_path(self, approval):
        return self.run_directory(approval.run_id, approval.owner) / "approvals" / f"{approval.approval_id}.json"

    def write_approval(self, approval):
        self.approval_path(approval).write_text(json.dumps(approval.to_dict()), encoding="utf-8")

    def test_create_persists_expected_layout_and_round_trips(self):
        approval = self.make_approval(remember=True, created_at=12, decided_at=13)

        created = self.approvals.create(approval)

        self.assertEqual(created, approval)
        path = self.approval_path(approval)
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent, self.run_directory(self.run_id) / "approvals")
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["risk"], "mutating")
        self.assertEqual(value["arguments_hash"], "a" * 64)
        self.assertIs(value["remember"], True)
        reopened = ApprovalStore(self.root)
        self.assertEqual(reopened.get(approval.approval_id, self.owner), approval)
        self.assertEqual(reopened.list_for_run(self.run_id, self.owner), [approval])

    def test_owner_isolation_and_no_unscoped_scan(self):
        self.make_run(self.run_id, owner="bob")
        alice = self.make_approval()
        bob = self.make_approval(owner="bob", tool_name="mcp.fixture.other")
        self.approvals.create(alice)
        self.approvals.create(bob)

        self.assertEqual(self.approvals.get(alice.approval_id, "alice"), alice)
        self.assertEqual(self.approvals.get(bob.approval_id, "bob"), bob)
        self.assertIsNone(self.approvals.get(alice.approval_id, "carol"))
        self.assertEqual(self.approvals.list_for_run(self.run_id, "carol"), [])
        with self.assertRaises(TypeError):
            self.approvals.get(alice.approval_id)
        with self.assertRaises(TypeError):
            self.approvals.list_for_run(self.run_id)
        for owner in (None, "", " \t\n", 1):
            with self.subTest(owner=owner):
                with self.assertRaises(ApprovalError):
                    self.approvals.get(alice.approval_id, owner)
                with self.assertRaises(ApprovalError):
                    self.approvals.list_for_run(self.run_id, owner)

        self.approval_path(bob).write_text("not-json", encoding="utf-8")
        self.assertEqual(self.approvals.get(alice.approval_id, "alice"), alice)

    def test_run_isolation_and_stable_creation_sort(self):
        self.make_run("run-2")
        late = self.make_approval(approval_id="z-late", created_at=20)
        same_b = self.make_approval(approval_id="b-same", created_at=10)
        same_a = self.make_approval(approval_id="a-same", created_at=10)
        other = self.make_approval(approval_id="other", run_id="run-2", created_at=1)
        for approval in (late, same_b, same_a, other):
            self.approvals.create(approval)

        self.assertEqual(
            [item.approval_id for item in self.approvals.list_for_run("run-1", "alice")],
            ["a-same", "b-same", "z-late"],
        )
        self.assertEqual(self.approvals.list_for_run("run-2", "alice"), [other])
        for approval in (late, same_b, same_a, other):
            self.assertEqual(self.approvals.get(approval.approval_id, "alice"), approval)

    def test_duplicate_id_conflicts_without_overwriting(self):
        self.make_run("run-2")
        original = self.make_approval()
        self.approvals.create(original)
        path = self.approval_path(original)
        before = path.read_bytes()

        duplicates = (
            original,
            replace(original, arguments_hash="f" * 64),
            replace(original, run_id="run-2"),
        )
        for duplicate in duplicates:
            with self.subTest(run_id=duplicate.run_id, hash=duplicate.arguments_hash):
                with self.assertRaises(ApprovalError) as raised:
                    self.approvals.create(duplicate)
                self.assertEqual(raised.exception.code, "approval_exists")
                self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.approval_path(replace(original, run_id="run-2")).exists())

    def test_consume_requires_entire_dataclass_to_match(self):
        self.make_run("run-2")
        self.make_run("run-1", owner="bob")
        original = self.make_approval()
        self.approvals.create(original)
        path = self.approval_path(original)
        before = path.read_bytes()
        changes = {
            "approval_id": "approval-other",
            "run_id": "run-2",
            "step_id": "step-other",
            "owner": "bob",
            "tool_name": "other.tool",
            "tool_revision": "2",
            "arguments_hash": "f" * 64,
            "risk": RiskLevel.DANGEROUS,
            "expires_at": original.expires_at + 1,
            "granted": False,
            "remember": True,
            "consumed": True,
            "created_at": original.created_at + 1,
            "decided_at": original.decided_at + 1,
            "consumed_at": 1,
        }
        for field, value in changes.items():
            with self.subTest(field=field):
                candidate = replace(original, **{field: value})
                snapshot = candidate.to_dict()
                self.assertIs(self.approvals.consume(candidate), False)
                self.assertEqual(candidate.to_dict(), snapshot)
                self.assertEqual(path.read_bytes(), before)

    def test_denied_expired_and_consumed_records_are_not_consumed(self):
        denied = self.make_approval(approval_id="denied", granted=False)
        expired = self.make_approval(approval_id="expired", expires_at=1)
        consumed = self.make_approval(approval_id="consumed")
        self.approvals.create(denied)
        self.approvals.create(expired)
        self.approvals.create(consumed)
        self.write_approval(replace(consumed, consumed=True, consumed_at=2))

        for approval in (denied, expired, replace(consumed, consumed=True, consumed_at=2)):
            with self.subTest(approval_id=approval.approval_id):
                path = self.approval_path(approval)
                before = path.read_bytes()
                self.assertIs(self.approvals.consume(approval), False)
                self.assertEqual(path.read_bytes(), before)

    def test_expiration_boundary_is_strict(self):
        boundary = self.make_approval(approval_id="boundary", expires_at=1000)
        after = self.make_approval(approval_id="after", expires_at=1000)
        before = self.make_approval(approval_id="before", expires_at=1000)
        for approval in (boundary, after, before):
            self.approvals.create(approval)

        with patch("core.agent_approvals.time.time", return_value=1000):
            self.assertIs(self.approvals.consume(boundary), False)
        with patch("core.agent_approvals.time.time", return_value=1000.001):
            self.assertIs(self.approvals.consume(after), False)
        with patch("core.agent_approvals.time.time", return_value=999.5):
            self.assertIs(self.approvals.consume(before), True)
        loaded = self.approvals.get("before", self.owner)
        self.assertIs(loaded.consumed, True)
        self.assertEqual(loaded.consumed_at, 999.5)

    def test_successful_consume_persists_timestamp_without_mutating_input(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        snapshot = approval.to_dict()

        with patch("core.agent_approvals.time.time", return_value=1234.5):
            self.assertIs(self.approvals.consume(approval), True)
            self.assertEqual(approval.to_dict(), snapshot)
            loaded = self.approvals.get(approval.approval_id, self.owner)
            self.assertEqual(loaded, replace(approval, consumed=True, consumed_at=1234.5))
            path = self.approval_path(approval)
            before = path.read_bytes()
            self.assertIs(self.approvals.consume(approval), False)
            self.assertEqual(path.read_bytes(), before)

    def test_repeated_consume_succeeds_only_once(self):
        approval = self.make_approval()
        self.approvals.create(approval)

        results = [self.approvals.consume(approval) for _ in range(5)]

        self.assertEqual(results, [True, False, False, False, False])
        loaded = self.approvals.get(approval.approval_id, self.owner)
        self.assertIs(loaded.consumed, True)
        self.assertGreater(loaded.consumed_at, 0)

    def test_concurrent_consume_succeeds_only_once(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        workers = 12
        barrier = threading.Barrier(workers)

        def consume():
            barrier.wait(timeout=5)
            return self.approvals.consume(approval)

        with ThreadPoolExecutor(max_workers=workers) as executor:
            results = list(executor.map(lambda _: consume(), range(workers)))

        self.assertEqual(sum(results), 1)
        self.assertIs(approval.consumed, False)
        self.assertIs(self.approvals.get(approval.approval_id, self.owner).consumed, True)

    def test_corrupt_approval_json_fails_closed_and_is_not_overwritten(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        path = self.approval_path(approval)
        path.write_bytes(b'{"approval_id":')
        before = path.read_bytes()

        for operation in (
            lambda: self.approvals.get(approval.approval_id, self.owner),
            lambda: self.approvals.list_for_run(self.run_id, self.owner),
            lambda: self.approvals.create(approval),
        ):
            with self.assertRaises(ApprovalError) as raised:
                operation()
            self.assertEqual(raised.exception.code, "store_corrupt")
        self.assertIs(self.approvals.consume(approval), False)
        self.assertEqual(path.read_bytes(), before)

    def test_invalid_persisted_approval_fields_fail_closed(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        path = self.approval_path(approval)
        valid = approval.to_dict()
        changes = (
            ("risk", "unknown"),
            ("granted", 1),
            ("remember", 0),
            ("consumed", 1),
            ("expires_at", float("nan")),
            ("created_at", -1),
            ("decided_at", True),
            ("consumed_at", float("inf")),
            ("arguments_hash", "A" * 64),
            ("tool_name", ""),
        )
        for field, value in changes:
            with self.subTest(field=field, value=value):
                path.write_text(json.dumps({**valid, field: value}), encoding="utf-8")
                before = path.read_bytes()
                with self.assertRaises(ApprovalError) as raised:
                    self.approvals.get(approval.approval_id, self.owner)
                self.assertEqual(raised.exception.code, "store_corrupt")
                with self.assertRaises(ApprovalError):
                    self.approvals.list_for_run(self.run_id, self.owner)
                with self.assertRaises(ApprovalError):
                    self.approvals.create(approval)
                self.assertIs(self.approvals.consume(approval), False)
                self.assertEqual(path.read_bytes(), before)

    def test_corrupt_run_json_fails_closed_without_touching_approval(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        run_path = self.run_directory(self.run_id) / "run.json"
        run_path.write_text('{"run_id":', encoding="utf-8")
        run_before = run_path.read_bytes()
        approval_before = self.approval_path(approval).read_bytes()
        new_approval = self.make_approval(approval_id="approval-2")

        with self.assertRaises(ApprovalError) as raised:
            self.approvals.create(new_approval)
        self.assertEqual(raised.exception.code, "store_corrupt")
        with self.assertRaises(ApprovalError):
            self.approvals.get(approval.approval_id, self.owner)
        with self.assertRaises(ApprovalError):
            self.approvals.list_for_run(self.run_id, self.owner)
        self.assertIs(self.approvals.consume(approval), False)
        self.assertEqual(run_path.read_bytes(), run_before)
        self.assertEqual(self.approval_path(approval).read_bytes(), approval_before)
        self.assertFalse(self.approval_path(new_approval).exists())

    def test_run_identity_mismatch_fails_closed(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        path = self.run_directory(self.run_id) / "run.json"
        valid = json.loads(path.read_text(encoding="utf-8"))
        cases = (("run_id", "other-run", "store_corrupt"), ("owner", "bob", "owner_mismatch"))
        for field, value, code in cases:
            with self.subTest(field=field):
                path.write_text(json.dumps({**valid, field: value}), encoding="utf-8")
                before = path.read_bytes()
                with self.assertRaises(ApprovalError) as raised:
                    self.approvals.get(approval.approval_id, self.owner)
                self.assertEqual(raised.exception.code, code)
                with self.assertRaises(ApprovalError):
                    self.approvals.list_for_run(self.run_id, self.owner)
                with self.assertRaises(ApprovalError):
                    self.approvals.create(self.make_approval(approval_id="approval-2"))
                self.assertIs(self.approvals.consume(approval), False)
                self.assertEqual(path.read_bytes(), before)

    def test_approval_identity_mismatch_is_corruption(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        path = self.approval_path(approval)
        valid = approval.to_dict()
        cases = (
            ("approval_id", "other-approval", "store_corrupt"),
            ("run_id", "other-run", "store_corrupt"),
            ("owner", "bob", "owner_mismatch"),
        )
        for field, value, code in cases:
            with self.subTest(field=field):
                path.write_text(json.dumps({**valid, field: value}), encoding="utf-8")
                before = path.read_bytes()
                with self.assertRaises(ApprovalError) as raised:
                    self.approvals.get(approval.approval_id, self.owner)
                self.assertEqual(raised.exception.code, code)
                with self.assertRaises(ApprovalError):
                    self.approvals.list_for_run(self.run_id, self.owner)
                with self.assertRaises(ApprovalError):
                    self.approvals.create(approval)
                self.assertIs(self.approvals.consume(approval), False)
                self.assertEqual(path.read_bytes(), before)

    def test_missing_run_never_creates_orphan_approval(self):
        approval = self.make_approval(run_id="missing-run")
        path = self.approval_path(approval)

        with self.assertRaises(ApprovalError) as raised:
            self.approvals.create(approval)
        self.assertEqual(raised.exception.code, "run_not_found")
        self.assertIsNone(self.approvals.get(approval.approval_id, self.owner))
        self.assertEqual(self.approvals.list_for_run("missing-run", self.owner), [])
        self.assertIs(self.approvals.consume(approval), False)
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())

    def test_deleted_run_hides_but_does_not_delete_existing_approval(self):
        approval = self.make_approval()
        self.approvals.create(approval)
        path = self.approval_path(approval)
        before = path.read_bytes()
        (self.run_directory(self.run_id) / "run.json").unlink()

        self.assertIsNone(self.approvals.get(approval.approval_id, self.owner))
        self.assertEqual(self.approvals.list_for_run(self.run_id, self.owner), [])
        with self.assertRaises(ApprovalError) as raised:
            self.approvals.create(approval)
        self.assertEqual(raised.exception.code, "run_not_found")
        self.assertIs(self.approvals.consume(approval), False)
        self.assertEqual(path.read_bytes(), before)

    def test_path_traversal_and_invalid_identifiers_are_rejected(self):
        invalid_ids = ("../escape", "..\\escape", "/absolute", "a/b", "a\\b", "a.b", "", "a" * 129)
        valid = self.make_approval()
        for invalid in invalid_ids:
            for field in ("approval_id", "run_id", "step_id"):
                with self.subTest(value=invalid, field=field):
                    candidate = replace(valid, **{field: invalid})
                    with self.assertRaises(ApprovalError) as raised:
                        self.approvals.create(candidate)
                    self.assertEqual(raised.exception.code, "path_invalid")
                    self.assertIs(self.approvals.consume(candidate), False)
            with self.assertRaises(ApprovalError):
                self.approvals.get(invalid, self.owner)
            with self.assertRaises(ApprovalError):
                self.approvals.list_for_run(invalid, self.owner)
        self.assertFalse((self.root / "escape").exists())

    def test_invalid_approval_values_are_rejected_by_create_and_consume(self):
        valid = self.make_approval()
        cases = [None, {}, object()]
        for field in ("owner", "tool_name", "tool_revision"):
            for value in ("", " \t\n", None, 1):
                cases.append(replace(valid, **{field: value}))
        cases.extend((
            replace(valid, risk="mutating"),
            replace(valid, risk=None),
            replace(valid, consumed=True),
        ))
        for value in ("", "A" * 64, "g" * 64, "a" * 63, "a" * 65, None):
            cases.append(replace(valid, arguments_hash=value))
        for field in ("granted", "remember", "consumed"):
            for value in (0, 1, None, "true"):
                cases.append(replace(valid, **{field: value}))
        for field in ("expires_at", "created_at", "decided_at", "consumed_at"):
            for value in (-1, float("nan"), float("inf"), True, None, "1"):
                cases.append(replace(valid, **{field: value}))

        for candidate in cases:
            with self.subTest(candidate=candidate):
                with self.assertRaises(ApprovalError) as raised:
                    self.approvals.create(candidate)
                self.assertEqual(raised.exception.code, "invalid_approval")
                self.assertIs(self.approvals.consume(candidate), False)
        self.assertFalse((self.run_directory(self.run_id) / "approvals").exists())

    def test_integer_timestamps_and_every_risk_level_round_trip(self):
        for index, risk in enumerate(RiskLevel):
            with self.subTest(risk=risk):
                approval = self.make_approval(
                    approval_id=f"approval-{index}",
                    risk=risk,
                    expires_at=2000,
                    created_at=0,
                    decided_at=1,
                    consumed_at=0,
                )
                self.assertEqual(self.approvals.create(approval), approval)
                self.assertEqual(self.approvals.get(approval.approval_id, self.owner), approval)

    def test_error_messages_do_not_expose_owner_or_tool_arguments(self):
        owner = "private-owner/秘密\nvalue"
        approval = self.make_approval(
            approval_id="private-approval",
            run_id="missing-private-run",
            owner=owner,
            tool_name="private.tool",
            arguments_hash="f" * 64,
        )
        with self.assertRaises(ApprovalError) as missing:
            self.approvals.create(approval)
        self.assertEqual(missing.exception.code, "run_not_found")
        self.assertNotIn(owner, str(missing.exception))

        self.runs.create_run(owner, "test", run_id="private-run")
        approval = replace(approval, run_id="private-run")
        run_path = self.run_directory("private-run", owner) / "run.json"
        value = json.loads(run_path.read_text(encoding="utf-8"))
        value["owner"] = "different-owner"
        run_path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(ApprovalError) as mismatch:
            self.approvals.get(approval.approval_id, owner)
        self.assertEqual(mismatch.exception.code, "owner_mismatch")
        self.assertNotIn(owner, str(mismatch.exception))
        self.assertNotIn(approval.tool_name, str(mismatch.exception))
        self.assertNotIn(approval.arguments_hash, str(mismatch.exception))


if __name__ == "__main__":
    unittest.main()
