"""Unified policy, approval, validation, and execution boundary for Agent tools."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import inspect
import json
import math
import time
from contextlib import suppress
from typing import Any, Awaitable, Callable, Protocol

from core.agent_contracts import (
    Approval,
    PolicyContext,
    PolicyDecision,
    SideEffect,
    ToolCallRecorder,
    ToolDescriptor,
    ToolResult,
    ToolResultStatus,
)
from core.agent_policy import PolicyEngine


AuditCallback = Callable[[dict[str, Any]], Any | Awaitable[Any]]
ApproveCallback = Callable[[dict[str, Any]], Any | Awaitable[Any]]


class ApprovalConsumer(Protocol):
    def consume(self, approval: Approval) -> bool: ...


_JSON_TYPES = frozenset({"object", "array", "string", "number", "integer", "boolean"})
_SCHEMA_KEYWORDS = frozenset({
    "type", "enum", "properties", "required", "additionalProperties",
    "minProperties", "maxProperties", "items", "minItems", "maxItems",
    "minLength", "maxLength", "minimum", "maximum", "title", "description",
    "default", "examples", "deprecated", "readOnly", "writeOnly", "$schema",
    "$id", "$comment",
})
_MAX_ERROR_CHARS = 500


class SchemaValidationError(ValueError):
    """An argument or tool schema does not satisfy the supported JSON Schema subset."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


def _is_json_value(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item) for key, item in value.items())
    return False


def _normalize_arguments(arguments: Any) -> tuple[dict[str, Any], str]:
    """Return a detached JSON object and the SHA-256 of its canonical representation."""
    if not isinstance(arguments, dict):
        raise SchemaValidationError("$", "arguments must be an object")
    try:
        canonical = json.dumps(
            arguments,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if not _is_json_value(arguments):
            raise SchemaValidationError("$", "arguments must contain only JSON values")
        normalized = json.loads(canonical)
    except SchemaValidationError:
        raise
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise SchemaValidationError("$", "arguments must be JSON serializable") from None
    return normalized, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_json_equal(left[key], right[key]) for key in left)
    return left == right


def _nonnegative_integer(schema: dict[str, Any], keyword: str, path: str) -> int | None:
    if keyword not in schema:
        return None
    value = schema[keyword]
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise SchemaValidationError(path, f"schema {keyword} must be a non-negative integer")
    return value


def _numeric_bound(schema: dict[str, Any], keyword: str, path: str) -> int | float | None:
    if keyword not in schema:
        return None
    value = schema[keyword]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SchemaValidationError(path, f"schema {keyword} must be a finite number")
    if isinstance(value, float) and not math.isfinite(value):
        raise SchemaValidationError(path, f"schema {keyword} must be a finite number")
    return value


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return (
            (isinstance(value, int) and not isinstance(value, bool))
            or (
                isinstance(value, float)
                and math.isfinite(value)
                and value.is_integer()
            )
        )
    if expected == "boolean":
        return isinstance(value, bool)
    return False


def _validate_schema(value: Any, schema: Any, path: str = "$") -> None:
    if not isinstance(schema, dict):
        raise SchemaValidationError(path, "schema must be an object")
    unsupported = sorted(set(schema) - _SCHEMA_KEYWORDS)
    if unsupported:
        raise SchemaValidationError(path, f"unsupported schema keyword: {unsupported[0]}")

    expected = schema.get("type")
    if "type" in schema and (
        not isinstance(expected, str) or expected not in _JSON_TYPES
    ):
        raise SchemaValidationError(path, f"unsupported schema type: {expected!r}")
    if expected is not None and not _matches_type(value, expected):
        raise SchemaValidationError(path, f"expected {expected}")

    if "enum" in schema:
        choices = schema["enum"]
        if not isinstance(choices, list):
            raise SchemaValidationError(path, "schema enum must be an array")
        if not any(_json_equal(value, choice) for choice in choices):
            raise SchemaValidationError(path, "value is not in enum")

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not isinstance(properties, dict) or any(
            not isinstance(key, str) for key in properties
        ):
            raise SchemaValidationError(path, "schema properties must be an object with string keys")
        required = schema.get("required", [])
        if not isinstance(required, list) or any(not isinstance(key, str) for key in required):
            raise SchemaValidationError(path, "schema required must be an array of strings")
        for key in required:
            if key not in value:
                raise SchemaValidationError(f"{path}.{key}", "required property is missing")
        for key, child_schema in properties.items():
            if key in value:
                _validate_schema(value[key], child_schema, f"{path}.{key}")

        additional = schema.get("additionalProperties", True)
        if not isinstance(additional, (bool, dict)):
            raise SchemaValidationError(path, "schema additionalProperties must be boolean or an object")
        for key, item in value.items():
            if key not in properties:
                if additional is False:
                    raise SchemaValidationError(f"{path}.{key}", "additional property is not allowed")
                if isinstance(additional, dict):
                    _validate_schema(item, additional, f"{path}.{key}")

        minimum = _nonnegative_integer(schema, "minProperties", path)
        maximum = _nonnegative_integer(schema, "maxProperties", path)
        if minimum is not None and len(value) < minimum:
            raise SchemaValidationError(path, f"expected at least {minimum} properties")
        if maximum is not None and len(value) > maximum:
            raise SchemaValidationError(path, f"expected at most {maximum} properties")

    if isinstance(value, list):
        if "items" in schema:
            items = schema["items"]
            if not isinstance(items, dict):
                raise SchemaValidationError(path, "schema items must be an object")
            for index, item in enumerate(value):
                _validate_schema(item, items, f"{path}[{index}]")
        minimum = _nonnegative_integer(schema, "minItems", path)
        maximum = _nonnegative_integer(schema, "maxItems", path)
        if minimum is not None and len(value) < minimum:
            raise SchemaValidationError(path, f"expected at least {minimum} items")
        if maximum is not None and len(value) > maximum:
            raise SchemaValidationError(path, f"expected at most {maximum} items")

    if isinstance(value, str):
        minimum = _nonnegative_integer(schema, "minLength", path)
        maximum = _nonnegative_integer(schema, "maxLength", path)
        if minimum is not None and len(value) < minimum:
            raise SchemaValidationError(path, f"expected at least {minimum} characters")
        if maximum is not None and len(value) > maximum:
            raise SchemaValidationError(path, f"expected at most {maximum} characters")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = _numeric_bound(schema, "minimum", path)
        maximum = _numeric_bound(schema, "maximum", path)
        if minimum is not None and value < minimum:
            raise SchemaValidationError(path, f"expected a value >= {minimum}")
        if maximum is not None and value > maximum:
            raise SchemaValidationError(path, f"expected a value <= {maximum}")


def _clip_error(value: Any, limit: int = _MAX_ERROR_CHARS) -> str:
    try:
        text = str(value)
    except Exception:
        text = "unknown error"
    return text[:limit]


def _enum_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


async def _send_audit(audit: AuditCallback | None, event: dict[str, Any]) -> None:
    if audit is None:
        return
    try:
        outcome = audit(dict(event))
        if inspect.isawaitable(outcome):
            await outcome
    except Exception:
        # Auditing is optional and must not turn a completed side effect into a retry.
        pass


class ToolGateway:
    """Registry and single execution boundary for server-owned tool handlers."""

    def __init__(self, approval_store: ApprovalConsumer | None = None) -> None:
        self._tools: dict[str, ToolDescriptor] = {}
        self._approval_store = approval_store

    def register(self, tool: ToolDescriptor) -> None:
        if not isinstance(tool, ToolDescriptor):
            raise TypeError("tool must be a ToolDescriptor")
        if not isinstance(tool.name, str) or not tool.name:
            raise ValueError("tool name must be a non-empty string")
        if not isinstance(tool.schema, dict):
            raise ValueError("tool schema must be an object")
        if not callable(tool.handler):
            raise ValueError("tool handler must be callable")
        if (
            not isinstance(tool.timeout_ms, int)
            or isinstance(tool.timeout_ms, bool)
            or tool.timeout_ms <= 0
        ):
            raise ValueError("tool timeout_ms must be a positive integer")
        self._tools[tool.name] = tool

    def unregister(self, tool_name: str) -> bool:
        return self._tools.pop(tool_name, None) is not None

    def get(self, tool_name: str) -> ToolDescriptor | None:
        return self._tools.get(tool_name)

    def list_tools(self) -> list[ToolDescriptor]:
        return [self._tools[name] for name in sorted(self._tools)]

    @staticmethod
    def _event(
        event_type: str,
        *,
        tool: ToolDescriptor | None,
        run_id: str,
        step_id: str,
        operation_id: str,
        arguments_hash: str = "",
        decision: PolicyDecision | None = None,
        result: ToolResult | None = None,
        error_code: str = "",
    ) -> dict[str, Any]:
        event: dict[str, Any] = {
            "type": event_type,
            "run_id": run_id,
            "step_id": step_id,
            "operation_id": operation_id,
        }
        if tool is not None:
            event.update(
                tool_name=tool.name,
                tool_revision=tool.revision,
                risk=_enum_value(decision.risk if decision is not None else tool.risk),
                side_effect=_enum_value(
                    result.side_effect if result is not None else tool.side_effect
                ),
            )
        if arguments_hash:
            event["arguments_hash"] = arguments_hash
        if result is not None:
            event["status"] = _enum_value(result.status)
        if error_code:
            event["error_code"] = error_code
        return event

    @staticmethod
    def _approval_error(
        approval: Approval | None,
        *,
        context: PolicyContext,
        run_id: str,
        step_id: str,
        tool: ToolDescriptor,
        decision: PolicyDecision,
        arguments_hash: str,
    ) -> str:
        if not isinstance(approval, Approval):
            return "approval_invalid"
        if (
            approval.owner != context.owner
            or not isinstance(run_id, str)
            or not run_id.strip()
            or not isinstance(step_id, str)
            or not step_id.strip()
            or approval.run_id != run_id
            or approval.step_id != step_id
            or approval.tool_name != tool.name
            or approval.tool_revision != tool.revision
            or approval.risk != decision.risk
            or approval.granted is not True
            or bool(approval.consumed)
        ):
            return "approval_invalid"
        try:
            if not approval.expires_at > time.time():
                return "approval_expired"
        except (TypeError, ValueError):
            return "approval_invalid"
        if approval.arguments_hash != arguments_hash:
            return "approval_arguments_mismatch"
        return ""

    @staticmethod
    async def _ask_approval(
        approve: ApproveCallback | None,
        *,
        tool: ToolDescriptor,
        decision: PolicyDecision,
        arguments: dict[str, Any],
        arguments_hash: str,
        run_id: str,
        step_id: str,
        operation_id: str,
    ) -> bool:
        if approve is None:
            return False
        request = {
            "name": tool.name,
            "tool": tool.name,
            "risk": decision.risk.value,
            "arguments": deepcopy(arguments),
            "run_id": run_id,
            "step_id": step_id,
            "operation_id": operation_id,
            "tool_revision": tool.revision,
            "arguments_hash": arguments_hash,
        }
        try:
            response = approve(request)
            if inspect.isawaitable(response):
                response = await response
        except Exception:
            return False
        if isinstance(response, dict):
            return response.get("granted") is True
        return response is True

    @staticmethod
    async def _invoke(tool: ToolDescriptor, arguments: dict[str, Any]) -> Any:
        async def invoke() -> Any:
            if inspect.iscoroutinefunction(tool.handler):
                return await tool.handler(arguments)
            value = await asyncio.to_thread(tool.handler, arguments)
            if inspect.isawaitable(value):
                return await value
            return value

        return await asyncio.wait_for(invoke(), timeout=tool.timeout_ms / 1000.0)

    async def execute(
        self,
        tool_name: str,
        arguments: Any,
        context: PolicyContext,
        *,
        run_id: str = "",
        step_id: str = "",
        approval: Approval | None = None,
        approve: ApproveCallback | None = None,
        operation_id: str = "",
        audit: AuditCallback | None = None,
        recorder: ToolCallRecorder | None = None,
    ) -> ToolResult:
        tool = self.get(tool_name)

        async def reject(error_code: str, summary: str) -> ToolResult:
            result = ToolResult(
                status=ToolResultStatus.DENIED,
                summary=_clip_error(summary),
                side_effect=SideEffect.NONE,
                error_code=error_code,
            )
            await _send_audit(
                audit,
                self._event(
                    "tool_execution_denied",
                    tool=tool,
                    run_id=run_id,
                    step_id=step_id,
                    operation_id=operation_id,
                    arguments_hash=arguments_hash,
                    decision=decision,
                    result=result,
                    error_code=error_code,
                ),
            )
            return result

        async def recording_failed(summary: str) -> ToolResult:
            result = ToolResult(
                status=ToolResultStatus.FAILED,
                summary=_clip_error(summary),
                side_effect=SideEffect.NONE,
                error_code="recording_failed",
            )
            await _send_audit(
                audit,
                self._event(
                    "tool_execution_finished",
                    tool=tool,
                    run_id=run_id,
                    step_id=step_id,
                    operation_id=operation_id,
                    arguments_hash=arguments_hash,
                    decision=decision,
                    result=result,
                    error_code=result.error_code,
                ),
            )
            return result

        arguments_hash = ""
        decision: PolicyDecision | None = None
        if tool is None:
            return await reject("tool_not_found", "tool is not registered")

        try:
            normalized, arguments_hash = _normalize_arguments(arguments)
            _validate_schema(normalized, tool.schema)
        except SchemaValidationError as exc:
            return await reject("invalid_arguments", exc.message)

        try:
            decision = PolicyEngine().evaluate(tool, context)
        except Exception:
            return await reject("policy_error", "tool policy evaluation failed")
        if not isinstance(decision, PolicyDecision):
            return await reject("policy_error", "tool policy returned an invalid decision")
        if decision.allowed is not True:
            return await reject(decision.code or "policy_denied", decision.reason)

        granted_tools = getattr(context, "granted_tools", frozenset())
        has_run_grant = (
            isinstance(granted_tools, (set, frozenset))
            and tool.name in granted_tools
        )
        if decision.requires_approval and not has_run_grant:
            if approval is not None:
                error_code = self._approval_error(
                    approval,
                    context=context,
                    run_id=run_id,
                    step_id=step_id,
                    tool=tool,
                    decision=decision,
                    arguments_hash=arguments_hash,
                )
                if error_code:
                    return await reject(error_code, "approval is not valid for this tool call")
                if self._approval_store is None:
                    return await reject(
                        "approval_store_unavailable",
                        "persistent approval consumption is unavailable",
                    )
                try:
                    consumed = self._approval_store.consume(approval)
                except Exception:
                    consumed = False
                if consumed is not True:
                    return await reject("approval_invalid", "approval could not be consumed")
            elif not await self._ask_approval(
                approve,
                tool=tool,
                decision=decision,
                arguments=normalized,
                arguments_hash=arguments_hash,
                run_id=run_id,
                step_id=step_id,
                operation_id=operation_id,
            ):
                return await reject("approval_denied", "tool execution was not approved")

        await _send_audit(
            audit,
            self._event(
                "tool_execution_started",
                tool=tool,
                run_id=run_id,
                step_id=step_id,
                operation_id=operation_id,
                arguments_hash=arguments_hash,
                decision=decision,
            ),
        )

        call_id = ""
        if recorder is not None:
            try:
                call_id = recorder.prepare(
                    tool_name=tool.name,
                    tool_revision=tool.revision,
                    arguments_hash=arguments_hash,
                    operation_id=operation_id or f"op-{arguments_hash[:24]}",
                    step_id=step_id,
                )
                if not isinstance(call_id, str) or not call_id:
                    raise ValueError("recorder returned an invalid call id")
            except Exception:
                return await recording_failed("工具调用未能持久化，未执行")
            try:
                recorder.dispatched(call_id)
            except Exception:
                with suppress(Exception):
                    recorder.finish(
                        call_id,
                        ToolResult(
                            status=ToolResultStatus.FAILED,
                            summary="工具派发状态未能持久化，未执行",
                            side_effect=SideEffect.NONE,
                            error_code="recording_failed",
                        ),
                    )
                return await recording_failed("工具派发状态未能持久化，未执行")

        try:
            value = await self._invoke(tool, deepcopy(normalized))
            if isinstance(value, ToolResult):
                result = value
            elif isinstance(value, dict):
                result = ToolResult(
                    status=ToolResultStatus.COMPLETED,
                    data=value,
                    side_effect=tool.side_effect,
                )
            else:
                raise TypeError("handler must return ToolResult or dict")
        except asyncio.TimeoutError:
            result = ToolResult(
                status=ToolResultStatus.TIMEOUT,
                summary="工具执行超时；副作用状态未知，不会自动重试",
                side_effect=SideEffect.UNKNOWN,
                error_code="timeout",
            )
        except asyncio.CancelledError:
            if recorder is not None and call_id:
                with suppress(Exception):
                    recorder.finish(
                        call_id,
                        ToolResult(
                            status=ToolResultStatus.UNKNOWN,
                            summary="工具执行被取消；副作用状态未知，不会自动重试",
                            side_effect=SideEffect.UNKNOWN,
                            error_code="cancelled",
                        ),
                    )
            await _send_audit(
                audit,
                self._event(
                    "tool_execution_finished",
                    tool=tool,
                    run_id=run_id,
                    step_id=step_id,
                    operation_id=operation_id,
                    arguments_hash=arguments_hash,
                    decision=decision,
                    error_code="cancelled",
                ),
            )
            raise
        except Exception as exc:
            result = ToolResult(
                status=ToolResultStatus.FAILED,
                summary="工具执行失败；副作用状态未知，不会自动重试",
                side_effect=SideEffect.UNKNOWN,
                error_code="handler_error",
            )

        if recorder is not None and call_id:
            try:
                recorder.finish(call_id, result)
            except Exception:
                result = ToolResult(
                    status=ToolResultStatus.UNKNOWN,
                    summary="工具已执行但结果未能持久化；不会自动重试",
                    side_effect=SideEffect.UNKNOWN,
                    error_code="recording_failed",
                )

        await _send_audit(
            audit,
            self._event(
                "tool_execution_finished",
                tool=tool,
                run_id=run_id,
                step_id=step_id,
                operation_id=operation_id,
                arguments_hash=arguments_hash,
                decision=decision,
                result=result,
                error_code=result.error_code,
            ),
        )
        return result
