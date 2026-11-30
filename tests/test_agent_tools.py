import asyncio
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import threading
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from core.agent_contracts import (
    Approval,
    PolicyContext,
    RiskLevel,
    SideEffect,
    ToolDescriptor,
    ToolMode,
    ToolResult,
    ToolResultStatus,
)
from core.agent_policy import PolicyEngine
from core.agent_tools import ToolGateway


def canonical_hash(arguments: dict) -> str:
    payload = json.dumps(
        arguments,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_context(**overrides) -> PolicyContext:
    values = {"owner": "owner-1", "entry": "test"}
    values.update(overrides)
    return PolicyContext(**values)


def make_tool(
    *,
    name: str = "fixture.read",
    handler=None,
    schema: dict | None = None,
    risk: RiskLevel = RiskLevel.READONLY,
    side_effect: SideEffect = SideEffect.NONE,
    scopes: frozenset[str] = frozenset(),
    modes: frozenset[ToolMode] = frozenset({ToolMode.EXECUTE}),
    timeout_ms: int = 1000,
    revision: str = "1",
) -> ToolDescriptor:
    return ToolDescriptor(
        name=name,
        source="builtin",
        schema=schema or {"type": "object", "properties": {}},
        handler=handler or (lambda arguments: {"ok": True}),
        risk=risk,
        side_effect=side_effect,
        scopes=scopes,
        modes=modes,
        timeout_ms=timeout_ms,
        revision=revision,
    )


def make_approval(
    tool: ToolDescriptor,
    arguments: dict,
    context: PolicyContext,
    *,
    run_id: str = "run-1",
    step_id: str = "step-1",
) -> Approval:
    return Approval(
        approval_id="approval-1",
        run_id=run_id,
        step_id=step_id,
        owner=context.owner,
        tool_name=tool.name,
        tool_revision=tool.revision,
        arguments_hash=canonical_hash(arguments),
        risk=tool.risk,
        expires_at=time.time() + 60,
        granted=True,
        consumed=False,
    )


class ToolGatewayRegistryTests(unittest.TestCase):
    def test_register_get_list_and_unregister(self):
        gateway = ToolGateway()
        first = make_tool(name="z.tool")
        second = make_tool(name="a.tool")

        gateway.register(first)
        gateway.register(second)

        self.assertIs(gateway.get("z.tool"), first)
        self.assertIsNone(gateway.get("missing"))
        self.assertEqual(gateway.list_tools(), [second, first])
        self.assertTrue(gateway.unregister("z.tool"))
        self.assertFalse(gateway.unregister("z.tool"))
        self.assertEqual(gateway.list_tools(), [second])

    def test_register_rejects_invalid_descriptors(self):
        gateway = ToolGateway()
        valid = make_tool()
        invalid = (
            replace(valid, name=""),
            replace(valid, schema=[]),
            replace(valid, handler=None),
            replace(valid, timeout_ms=0),
            replace(valid, timeout_ms=True),
        )
        for tool in invalid:
            with self.subTest(tool=tool):
                with self.assertRaises((TypeError, ValueError)):
                    gateway.register(tool)
        with self.assertRaises(TypeError):
            gateway.register(object())
        self.assertEqual(gateway.list_tools(), [])


class ToolGatewayExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.approvals = Mock()
        self.approvals.consume.return_value = True
        self.gateway = ToolGateway(self.approvals)
        self.context = make_context()

    async def test_unknown_tool_is_denied(self):
        result = await self.gateway.execute("missing", {}, self.context)
        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(result.error_code, "tool_not_found")
        self.assertEqual(result.side_effect, SideEffect.NONE)

    async def test_execute_calls_policy_engine_with_tool_and_context(self):
        tool = make_tool()
        self.gateway.register(tool)
        engine = PolicyEngine()
        with patch("core.agent_tools.PolicyEngine", return_value=engine) as factory:
            with patch.object(engine, "evaluate", wraps=engine.evaluate) as evaluate:
                result = await self.gateway.execute(tool.name, {}, self.context)

        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        factory.assert_called_once_with()
        evaluate.assert_called_once_with(tool, self.context)

    async def test_schema_accepts_supported_json_types_and_constraints(self):
        schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 4},
                "count": {"type": "integer", "minimum": 1, "maximum": 3},
                "ratio": {"type": "number", "minimum": 0.5, "maximum": 1.5},
                "enabled": {"type": "boolean"},
                "tags": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["a", "b"]},
                    "minItems": 1,
                    "maxItems": 2,
                },
                "nested": {
                    "type": "object",
                    "properties": {"value": {"type": "number"}},
                    "required": ["value"],
                    "additionalProperties": False,
                    "minProperties": 1,
                    "maxProperties": 1,
                },
                "extra": {
                    "type": "object",
                    "additionalProperties": {"type": "integer"},
                },
            },
            "required": ["name", "count", "ratio", "enabled", "tags", "nested"],
            "additionalProperties": False,
        }
        calls = []

        def handler(arguments):
            calls.append(arguments)
            return {"accepted": True}

        self.gateway.register(make_tool(handler=handler, schema=schema))
        arguments = {
            "name": "test",
            "count": 2.0,
            "ratio": 1,
            "enabled": False,
            "tags": ["a", "b"],
            "nested": {"value": 0},
            "extra": {"one": 1},
        }
        result = await self.gateway.execute("fixture.read", arguments, self.context)

        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(result.data, {"accepted": True})
        self.assertEqual(calls, [arguments])

    async def test_schema_rejects_required_additional_enum_and_size_violations(self):
        schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 4},
                "count": {"type": "integer", "minimum": 1, "maximum": 3},
                "ratio": {"type": "number", "minimum": 0.5, "maximum": 1.5},
                "enabled": {"type": "boolean"},
                "tags": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["a", "b"]},
                    "minItems": 1,
                    "maxItems": 2,
                },
                "nested": {
                    "type": "object",
                    "properties": {"value": {"type": "number"}},
                    "required": ["value"],
                    "additionalProperties": False,
                },
            },
            "required": ["name", "count", "ratio", "enabled", "tags", "nested"],
            "additionalProperties": False,
        }
        calls = []
        self.gateway.register(
            make_tool(handler=lambda arguments: calls.append(arguments), schema=schema)
        )
        valid = {
            "name": "test",
            "count": 2,
            "ratio": 1,
            "enabled": True,
            "tags": ["a"],
            "nested": {"value": 1},
        }
        cases = [
            ({key: value for key, value in valid.items() if key != "name"}, "missing required"),
            ({**valid, "unknown": 1}, "additional property"),
            ({**valid, "name": "x"}, "minLength"),
            ({**valid, "name": "abcde"}, "maxLength"),
            ({**valid, "count": 0}, "minimum"),
            ({**valid, "count": 4}, "maximum"),
            ({**valid, "count": 1.5}, "integer"),
            ({**valid, "count": True}, "boolean is not integer"),
            ({**valid, "ratio": 0}, "number minimum"),
            ({**valid, "ratio": 2}, "number maximum"),
            ({**valid, "ratio": False}, "boolean is not number"),
            ({**valid, "enabled": 1}, "boolean"),
            ({**valid, "tags": []}, "minItems"),
            ({**valid, "tags": ["a", "b", "a"]}, "maxItems"),
            ({**valid, "tags": ["c"]}, "enum"),
            ({**valid, "tags": [1]}, "array item type"),
            ({**valid, "nested": {}}, "nested required"),
            ({**valid, "nested": {"value": 1, "other": 2}}, "nested additional"),
            ({**valid, "nested": []}, "object type"),
        ]
        for arguments, label in cases:
            with self.subTest(label=label):
                result = await self.gateway.execute("fixture.read", arguments, self.context)
                self.assertEqual(result.status, ToolResultStatus.DENIED)
                self.assertEqual(result.error_code, "invalid_arguments")
        self.assertEqual(calls, [])

    async def test_invalid_schema_type_is_denied_without_raising(self):
        calls = []
        self.gateway.register(
            make_tool(
                handler=lambda arguments: calls.append(arguments),
                schema={"type": ["string", "null"], "properties": {}},
            )
        )
        result = await self.gateway.execute("fixture.read", {}, self.context)
        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(result.error_code, "invalid_arguments")
        self.assertEqual(calls, [])

    async def test_arguments_must_be_dict_and_json_serializable(self):
        calls = []
        self.gateway.register(make_tool(handler=lambda arguments: calls.append(arguments)))
        cyclic = {}
        cyclic["self"] = cyclic
        cases = [
            None,
            [],
            "{}",
            1,
            {"bad": object()},
            {"bad": {1, 2}},
            {"bad": float("nan")},
            {"bad": float("inf")},
            {"bad": (1, 2)},
            {1: "non-string key"},
            cyclic,
        ]
        for arguments in cases:
            with self.subTest(arguments=type(arguments).__name__):
                result = await self.gateway.execute("fixture.read", arguments, self.context)
                self.assertEqual(result.status, ToolResultStatus.DENIED)
                self.assertEqual(result.error_code, "invalid_arguments")
        self.assertEqual(calls, [])

    async def test_scope_denial_cannot_be_bypassed_by_granted_tools(self):
        calls = []
        tool = make_tool(
            risk=RiskLevel.DANGEROUS,
            scopes=frozenset({"server:files"}),
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        context = make_context(
            server_ids=frozenset({"server:other"}),
            granted_tools=frozenset({tool.name}),
        )
        result = await self.gateway.execute(tool.name, {}, context, run_id="run-1")

        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(result.error_code, "scope_denied")
        self.assertEqual(calls, [])

    async def test_valid_approval_allows_execution(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            side_effect=SideEffect.REVERSIBLE,
            handler=lambda arguments: calls.append(arguments) or {"written": True},
        )
        self.gateway.register(tool)
        arguments = {"b": 2, "a": "值"}
        approval = make_approval(tool, arguments, self.context)
        result = await self.gateway.execute(
            tool.name,
            arguments,
            self.context,
            run_id="run-1",
            step_id="step-1",
            approval=approval,
            operation_id="operation-1",
        )

        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(result.data, {"written": True})
        self.assertEqual(result.side_effect, SideEffect.REVERSIBLE)
        self.assertEqual(calls, [arguments])
        self.approvals.consume.assert_called_once_with(approval)

    async def test_approval_rejects_denied_expired_consumed_and_hash_mismatch(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        arguments = {"value": 1}
        valid = make_approval(tool, arguments, self.context)
        cases = [
            (replace(valid, granted=False), "approval_invalid"),
            (replace(valid, expires_at=time.time() - 1), "approval_expired"),
            (replace(valid, consumed=True), "approval_invalid"),
            (replace(valid, arguments_hash="0" * 64), "approval_arguments_mismatch"),
        ]
        for approval, error_code in cases:
            with self.subTest(error_code=error_code, approval=approval):
                result = await self.gateway.execute(
                    tool.name,
                    arguments,
                    self.context,
                    run_id="run-1",
                    step_id="step-1",
                    approval=approval,
                )
                self.assertEqual(result.status, ToolResultStatus.DENIED)
                self.assertEqual(result.error_code, error_code)
        self.assertEqual(calls, [])

    async def test_approval_must_match_owner_run_step_tool_revision_and_risk(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        arguments = {"value": 1}
        valid = make_approval(tool, arguments, self.context)
        cases = [
            replace(valid, owner="other-owner"),
            replace(valid, run_id="other-run"),
            replace(valid, step_id="other-step"),
            replace(valid, tool_name="other.tool"),
            replace(valid, tool_revision="2"),
            replace(valid, risk=RiskLevel.DANGEROUS),
        ]
        for approval in cases:
            with self.subTest(approval=approval):
                result = await self.gateway.execute(
                    tool.name,
                    arguments,
                    self.context,
                    run_id="run-1",
                    step_id="step-1",
                    approval=approval,
                )
                self.assertEqual(result.status, ToolResultStatus.DENIED)
                self.assertEqual(result.error_code, "approval_invalid")
        self.assertEqual(calls, [])

    async def test_missing_or_invalid_approval_does_not_fall_back_to_callback(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        arguments = {"value": 1}
        invalid = replace(make_approval(tool, arguments, self.context), granted=False)
        approve = AsyncMock(return_value={"granted": True})

        missing = await self.gateway.execute(tool.name, arguments, self.context)
        rejected = await self.gateway.execute(
            tool.name,
            arguments,
            self.context,
            run_id="run-1",
            step_id="step-1",
            approval=invalid,
            approve=approve,
        )

        self.assertEqual(missing.status, ToolResultStatus.DENIED)
        self.assertEqual(missing.error_code, "approval_denied")
        self.assertEqual(rejected.status, ToolResultStatus.DENIED)
        approve.assert_not_awaited()
        self.assertEqual(calls, [])

    async def test_persistent_approval_requires_store_and_successful_consumption(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments) or {"done": True},
        )
        approval = make_approval(tool, {"value": 1}, self.context)
        gateway = ToolGateway()
        gateway.register(tool)
        self.gateway.register(tool)

        unavailable = await gateway.execute(
            tool.name, {"value": 1}, self.context,
            run_id="run-1", step_id="step-1", approval=approval,
        )
        self.assertEqual(unavailable.error_code, "approval_store_unavailable")
        self.assertEqual(calls, [])

        self.approvals.consume.return_value = False
        already_consumed = await self.gateway.execute(
            tool.name, {"value": 1}, self.context,
            run_id="run-1", step_id="step-1", approval=approval,
        )
        self.assertEqual(already_consumed.error_code, "approval_invalid")
        self.assertEqual(calls, [])

        self.approvals.consume.return_value = True
        allowed = await self.gateway.execute(
            tool.name, {"value": 1}, self.context,
            run_id="run-1", step_id="step-1", approval=approval,
        )
        self.assertEqual(allowed.status, ToolResultStatus.COMPLETED)
        self.assertEqual(calls, [{"value": 1}])
        self.assertEqual(self.approvals.consume.call_count, 2)

    async def test_persistent_approval_requires_nonempty_run_and_step(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        approval = make_approval(tool, {}, self.context)
        for run_id, step_id in (("", "step-1"), (" ", "step-1"), ("run-1", ""), ("run-1", " ")):
            with self.subTest(run_id=run_id, step_id=step_id):
                result = await self.gateway.execute(
                    tool.name, {}, self.context,
                    run_id=run_id, step_id=step_id, approval=approval,
                )
                self.assertEqual(result.error_code, "approval_invalid")
        self.approvals.consume.assert_not_called()
        self.assertEqual(calls, [])

    async def test_unsupported_schema_validation_keywords_fail_closed(self):
        calls = []
        constraints = (
            ("pattern", "^[a-z]+$"),
            ("$ref", "#/definitions/value"),
            ("oneOf", [{"type": "string"}]),
            ("anyOf", [{"type": "string"}]),
            ("allOf", [{"type": "string"}]),
            ("const", "fixed"),
            ("exclusiveMinimum", 0),
            ("multipleOf", 2),
            ("format", "email"),
        )
        for keyword, constraint in constraints:
            with self.subTest(keyword=keyword):
                self.gateway.register(make_tool(
                    handler=lambda arguments: calls.append(arguments),
                    schema={
                        "type": "object",
                        "properties": {"value": {"type": "string", keyword: constraint}},
                    },
                ))
                result = await self.gateway.execute("fixture.read", {"value": "abc"}, self.context)
                self.assertEqual(result.status, ToolResultStatus.DENIED)
                self.assertEqual(result.error_code, "invalid_arguments")
        self.assertEqual(calls, [])

    async def test_approval_callback_allows_or_denies_without_executing_on_denial(self):
        calls = []

        def handler(arguments):
            calls.append(arguments)
            return {"done": True}

        tool = make_tool(name="fixture.write", risk=RiskLevel.MUTATING, handler=handler)
        self.gateway.register(tool)
        arguments = {"value": 1}
        approve = AsyncMock(return_value={"granted": True, "remember": False})
        allowed = await self.gateway.execute(
            tool.name,
            arguments,
            self.context,
            run_id="run-1",
            step_id="step-1",
            approve=approve,
            operation_id="operation-1",
        )

        self.assertEqual(allowed.status, ToolResultStatus.COMPLETED)
        approve.assert_awaited_once()
        request = approve.await_args.args[0]
        self.assertEqual(request["tool"], tool.name)
        self.assertEqual(request["risk"], "mutating")
        self.assertEqual(request["arguments"], arguments)
        self.assertEqual(request["arguments_hash"], canonical_hash(arguments))
        self.assertEqual(request["run_id"], "run-1")
        self.assertEqual(request["step_id"], "step-1")
        self.assertEqual(request["operation_id"], "operation-1")
        self.assertEqual(calls, [arguments])

        approve.return_value = {"granted": False}
        denied = await self.gateway.execute(tool.name, arguments, self.context, approve=approve)
        self.assertEqual(denied.status, ToolResultStatus.DENIED)
        self.assertEqual(denied.error_code, "approval_denied")
        self.assertEqual(calls, [arguments])

    async def test_approval_callback_exception_denies_without_execution(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments),
        )
        self.gateway.register(tool)
        approve = AsyncMock(side_effect=RuntimeError("approval unavailable"))
        result = await self.gateway.execute(tool.name, {}, self.context, approve=approve)
        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(result.error_code, "approval_denied")
        self.assertEqual(calls, [])

    async def test_granted_tools_requires_exact_name_but_trusted_tools_does_not_bypass(self):
        calls = []
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            handler=lambda arguments: calls.append(arguments) or {"done": True},
        )
        self.gateway.register(tool)
        approve = AsyncMock(return_value={"granted": False})
        granted = make_context(granted_tools=frozenset({tool.name}))
        allowed = await self.gateway.execute(tool.name, {}, granted, approve=approve)
        self.assertEqual(allowed.status, ToolResultStatus.COMPLETED)
        approve.assert_not_awaited()

        for granted_name in ("fixture.*", "write", "FIXTURE.WRITE"):
            with self.subTest(granted_name=granted_name):
                context = make_context(granted_tools=frozenset({granted_name}))
                result = await self.gateway.execute(tool.name, {}, context, approve=approve)
                self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(approve.await_count, 3)

        trusted = make_context(trusted_tools=frozenset({tool.name}))
        result = await self.gateway.execute(tool.name, {}, trusted, approve=approve)
        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(approve.await_count, 4)
        self.assertEqual(calls, [{}])

    async def test_sync_dict_result_is_wrapped_and_async_tool_result_is_preserved(self):
        sync_calls = []

        def sync_handler(arguments):
            sync_calls.append(arguments)
            return {"value": arguments["value"]}

        self.gateway.register(make_tool(name="fixture.sync", handler=sync_handler))
        sync_result = await self.gateway.execute(
            "fixture.sync", {"value": 3}, self.context
        )
        self.assertEqual(sync_result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(sync_result.data, {"value": 3})
        self.assertEqual(sync_calls, [{"value": 3}])

        expected = ToolResult(
            status=ToolResultStatus.COMPLETED,
            summary="async result",
            data={"async": True},
            side_effect=SideEffect.REVERSIBLE,
        )

        async def async_handler(arguments):
            return expected

        self.gateway.register(make_tool(name="fixture.async", handler=async_handler))
        async_result = await self.gateway.execute("fixture.async", {}, self.context)
        self.assertIs(async_result, expected)

    async def test_sync_handler_returning_awaitable_is_supported(self):
        async def value():
            return {"awaited": True}

        self.gateway.register(make_tool(handler=lambda arguments: value()))
        result = await self.gateway.execute("fixture.read", {}, self.context)
        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(result.data, {"awaited": True})

    async def test_async_timeout_returns_unknown_and_never_retries(self):
        calls = []

        async def handler(arguments):
            calls.append(arguments)
            await asyncio.sleep(10)

        self.gateway.register(make_tool(handler=handler, timeout_ms=10))
        result = await self.gateway.execute("fixture.read", {}, self.context)

        self.assertEqual(result.status, ToolResultStatus.TIMEOUT)
        self.assertEqual(result.side_effect, SideEffect.UNKNOWN)
        self.assertEqual(result.error_code, "timeout")
        self.assertEqual(calls, [{}])

    async def test_sync_timeout_is_enforced_without_blocking_or_retrying(self):
        calls = []
        finished = threading.Event()

        def handler(arguments):
            calls.append(arguments)
            time.sleep(0.05)
            finished.set()
            return {"late": True}

        self.gateway.register(make_tool(handler=handler, timeout_ms=10))
        try:
            result = await self.gateway.execute("fixture.read", {}, self.context)
            self.assertEqual(result.status, ToolResultStatus.TIMEOUT)
            self.assertEqual(result.side_effect, SideEffect.UNKNOWN)
            self.assertEqual(calls, [{}])
        finally:
            finished.wait(1)

    async def test_cancellation_propagates_and_emits_finished_audit(self):
        started = asyncio.Event()
        events = []

        async def handler(arguments):
            started.set()
            await asyncio.sleep(10)

        self.gateway.register(make_tool(handler=handler))
        task = asyncio.create_task(self.gateway.execute(
            "fixture.read", {}, self.context,
            run_id="run-1", step_id="step-1", operation_id="operation-1",
            audit=events.append,
        ))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

        self.assertEqual([event["type"] for event in events], [
            "tool_execution_started", "tool_execution_finished",
        ])
        self.assertEqual(events[-1]["error_code"], "cancelled")

    async def test_handler_exception_is_failed_without_raw_details(self):
        calls = []
        private_detail = "private-handler-detail-" + "x" * 2000

        def handler(arguments):
            calls.append(arguments)
            raise RuntimeError(private_detail)

        self.gateway.register(make_tool(handler=handler))
        result = await self.gateway.execute("fixture.read", {}, self.context)

        self.assertEqual(result.status, ToolResultStatus.FAILED)
        self.assertEqual(result.side_effect, SideEffect.UNKNOWN)
        self.assertEqual(result.error_code, "handler_error")
        self.assertEqual(result.summary, "工具执行失败；副作用状态未知，不会自动重试")
        self.assertNotIn(private_detail, result.summary)
        self.assertEqual(calls, [{}])

    async def test_invalid_handler_return_is_failed(self):
        self.gateway.register(make_tool(handler=lambda arguments: "not a result"))
        result = await self.gateway.execute("fixture.read", {}, self.context)
        self.assertEqual(result.status, ToolResultStatus.FAILED)
        self.assertEqual(result.error_code, "handler_error")

    async def test_approval_hash_uses_canonical_json_and_callback_mutation_is_isolated(self):
        calls = []

        def handler(arguments):
            calls.append(arguments)
            return {"ok": True}

        tool = make_tool(name="fixture.write", risk=RiskLevel.MUTATING, handler=handler)
        self.gateway.register(tool)
        arguments = {"z": "值", "a": {"second": 2, "first": 1}}

        seen_hashes = []

        async def approve(request):
            seen_hashes.append(request["arguments_hash"])
            request["arguments"]["z"] = "mutated"
            return {"granted": True}

        result = await self.gateway.execute(
            tool.name,
            arguments,
            self.context,
            run_id="run-1",
            step_id="step-1",
            approve=approve,
        )
        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(seen_hashes, [canonical_hash(arguments)])
        self.assertEqual(calls, [arguments])
        self.assertEqual(arguments["z"], "值")

    async def test_audit_emits_start_and_finish_without_arguments_or_credentials(self):
        events = []

        async def audit(event):
            events.append(deepcopy(event))

        schema = {
            "type": "object",
            "properties": {"token": {"type": "string"}, "value": {"type": "integer"}},
            "required": ["token", "value"],
            "additionalProperties": False,
        }
        tool = make_tool(
            name="fixture.write",
            risk=RiskLevel.MUTATING,
            schema=schema,
            handler=lambda arguments: {"written": True},
        )
        self.gateway.register(tool)
        arguments = {"token": "secret-credential", "value": 1}
        approval = make_approval(tool, arguments, self.context)
        result = await self.gateway.execute(
            tool.name,
            arguments,
            self.context,
            run_id="run-1",
            step_id="step-1",
            approval=approval,
            operation_id="operation-1",
            audit=audit,
        )

        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual([event["type"] for event in events], [
            "tool_execution_started",
            "tool_execution_finished",
        ])
        for event in events:
            self.assertEqual(event["tool_name"], tool.name)
            self.assertEqual(event["tool_revision"], tool.revision)
            self.assertEqual(event["run_id"], "run-1")
            self.assertEqual(event["step_id"], "step-1")
            self.assertEqual(event["operation_id"], "operation-1")
            self.assertEqual(event["arguments_hash"], canonical_hash(arguments))
            self.assertNotIn("arguments", event)
            self.assertNotIn("token", event)
        self.assertEqual(events[-1]["status"], "completed")
        serialized = json.dumps(events)
        self.assertNotIn("secret-credential", serialized)
        self.assertNotIn('"arguments":', serialized)

    async def test_sync_audit_and_audit_failure_do_not_change_tool_result(self):
        events = []
        self.gateway.register(make_tool())
        result = await self.gateway.execute(
            "fixture.read", {}, self.context, audit=events.append
        )
        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        self.assertEqual(len(events), 2)

        def broken_audit(event):
            raise RuntimeError("audit unavailable")

        result = await self.gateway.execute(
            "fixture.read", {}, self.context, audit=broken_audit
        )
        self.assertEqual(result.status, ToolResultStatus.COMPLETED)

    async def test_denied_execution_has_credential_free_audit_event(self):
        events = []
        self.gateway.register(
            make_tool(
                schema={
                    "type": "object",
                    "properties": {"token": {"type": "integer"}},
                    "additionalProperties": False,
                }
            )
        )
        result = await self.gateway.execute(
            "fixture.read",
            {"token": "secret-credential"},
            self.context,
            audit=events.append,
        )
        self.assertEqual(result.status, ToolResultStatus.DENIED)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "tool_execution_denied")
        self.assertNotIn("secret-credential", json.dumps(events))
        self.assertNotIn("arguments", events[0])
    async def test_recorder_tracks_prepare_dispatch_and_finish_without_raw_arguments(self):
        calls = []
        self.gateway.register(make_tool(handler=lambda arguments: calls.append(arguments) or {"ok": True}))
        recorder = Mock()
        recorder.prepare.return_value = "call-1"

        result = await self.gateway.execute(
            "fixture.read",
            {"value": 1},
            self.context,
            run_id="run-1",
            step_id="step-1",
            operation_id="operation-1",
            recorder=recorder,
        )

        self.assertEqual(result.status, ToolResultStatus.COMPLETED)
        recorder.prepare.assert_called_once_with(
            tool_name="fixture.read",
            tool_revision="1",
            arguments_hash=canonical_hash({"value": 1}),
            operation_id="operation-1",
            step_id="step-1",
        )
        recorder.dispatched.assert_called_once_with("call-1")
        recorder.finish.assert_called_once_with("call-1", result)
        self.assertNotIn("arguments", recorder.prepare.call_args.kwargs)
        self.assertEqual(calls, [{"value": 1}])

    async def test_recorder_prepare_failure_prevents_dispatch(self):
        calls = []
        self.gateway.register(make_tool(handler=lambda arguments: calls.append(arguments)))
        recorder = Mock()
        recorder.prepare.side_effect = OSError("disk full")

        result = await self.gateway.execute(
            "fixture.read", {}, self.context, recorder=recorder
        )

        self.assertEqual(result.status, ToolResultStatus.FAILED)
        self.assertEqual(result.error_code, "recording_failed")
        self.assertEqual(result.side_effect, SideEffect.NONE)
        recorder.dispatched.assert_not_called()
        recorder.finish.assert_not_called()
        self.assertEqual(calls, [])

    async def test_recorder_finish_failure_returns_unknown_after_execution(self):
        calls = []
        self.gateway.register(make_tool(handler=lambda arguments: calls.append(arguments) or {"ok": True}))
        recorder = Mock()
        recorder.prepare.return_value = "call-1"
        recorder.finish.side_effect = OSError("disk full")

        result = await self.gateway.execute(
            "fixture.read", {}, self.context, recorder=recorder
        )

        self.assertEqual(result.status, ToolResultStatus.UNKNOWN)
        self.assertEqual(result.error_code, "recording_failed")
        self.assertEqual(result.side_effect, SideEffect.UNKNOWN)
        self.assertEqual(calls, [{}])

    async def test_cancellation_records_unknown_before_propagating(self):
        started = asyncio.Event()

        async def handler(arguments):
            started.set()
            await asyncio.sleep(10)

        self.gateway.register(make_tool(handler=handler))
        recorder = Mock()
        recorder.prepare.return_value = "call-1"
        task = asyncio.create_task(self.gateway.execute(
            "fixture.read", {}, self.context, recorder=recorder
        ))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

        recorded = recorder.finish.call_args.args[1]
        self.assertEqual(recorded.status, ToolResultStatus.UNKNOWN)
        self.assertEqual(recorded.side_effect, SideEffect.UNKNOWN)
        self.assertEqual(recorded.error_code, "cancelled")


if __name__ == "__main__":
    unittest.main()
