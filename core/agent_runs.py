"""Persistent background Agent runs, tool-call recording, and safe recovery."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from enum import Enum
from functools import partial
import inspect
import json
import math
import re
import time
from typing import Any

from core.agent_contracts import (
    RunRecord,
    RunStatus,
    SideEffect,
    StepRecord,
    StepStatus,
    ToolCallRecorder,
    ToolCallStatus,
    ToolResult,
    ToolResultStatus,
)
from core.agent_store import AgentStore, StoreError


_MAX_TEXT_CHARS = 2000
_MAX_PROPOSAL_TEXT_CHARS = 16000
_MAX_KEY_CHARS = 128
_MAX_ITEMS = 100
_MAX_DEPTH = 8
_MAX_NODES = 512
_MAX_JSON_BYTES = 48 * 1024
_MAX_EVENT_TYPE_CHARS = 128
_MAX_ERROR_CHARS = 500
_TRUNCATION_MARKER = "...[truncated]"
_ROUND_RE = re.compile(r"round-(0|[1-9][0-9]*)\Z", re.ASCII)
_ERROR_CODE_RE = re.compile(r"[A-Za-z0-9_.:-]{0,100}\Z", re.ASCII)
_BEARER_RE = re.compile(r"\b(?:bearer|basic)\s+[^\s,;\"']+", re.IGNORECASE | re.ASCII)
_CREDENTIAL_VALUE_RE = re.compile(
    r"\b[A-Za-z0-9_-]*(?:token|password|secret|authorization|api[_-]?key|credentials?)"
    r"[A-Za-z0-9_-]*[\"']?\s*[:=]\s*[\"']?[^\s,;\"']+",
    re.IGNORECASE | re.ASCII,
)
_CREDENTIAL_IDENTIFIER_RE = re.compile(
    r"(?:^|[-_])(?:token|password|secret|authorization|apikey|credentials?)(?:[-_]|$)",
    re.IGNORECASE | re.ASCII,
)
_ALWAYS_SENSITIVE_KEY_PARTS = (
    "token",
    "password",
    "secret",
    "authorization",
    "apikey",
    "headers",
    "credentials",
    "credential",
)
_INTERNAL_KEY_PARTS = ("prompt", "messages", "arguments")
_TERMINAL_RUN_STATUSES = frozenset({
    RunStatus.SUCCEEDED,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
})
_ACTIVE_STEP_STATUSES = frozenset({
    StepStatus.PENDING,
    StepStatus.RUNNING,
    StepStatus.WAITING_INPUT,
    StepStatus.WAITING_APPROVAL,
})
_NO_FIT = object()


def _clip_text(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    marker = _TRUNCATION_MARKER
    if limit <= len(marker):
        return value[:limit]
    return value[:limit - len(marker)] + marker


def _redact_text(value: str) -> str:
    """Remove obvious inline credentials while retaining ordinary prose."""
    if _BEARER_RE.search(value) or _CREDENTIAL_VALUE_RE.search(value):
        return "[redacted]"
    if _CREDENTIAL_IDENTIFIER_RE.search(value):
        return "[redacted]"
    return value


def _sensitive_key(key: str, *, proposal_content: bool = False) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", key.lower())
    if any(part in compact for part in _ALWAYS_SENSITIVE_KEY_PARTS):
        return True
    internal_parts = ("messages", "arguments") if proposal_content else _INTERNAL_KEY_PARTS
    return any(part in compact for part in internal_parts)


def _encode_json(value: Any) -> bytes | None:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError):
        return None


def _fit_json(value: Any, max_bytes: int) -> Any:
    """Return a detached JSON value within a byte budget, preserving its shape."""
    if max_bytes < 2:
        return _NO_FIT
    encoded = _encode_json(value)
    if encoded is not None and len(encoded) <= max_bytes:
        return value

    if isinstance(value, str):
        low, high = 0, len(value)
        best = ""
        while low <= high:
            middle = (low + high) // 2
            candidate = value[:middle]
            candidate_bytes = _encode_json(candidate)
            if candidate_bytes is not None and len(candidate_bytes) <= max_bytes:
                best = candidate
                low = middle + 1
            else:
                high = middle - 1
        return best

    if isinstance(value, dict):
        entries = list(value.items())

        def overhead(count: int) -> int:
            if count == 0:
                return 2
            keys = sum(len(_encode_json(key) or b"") + 1 for key, _ in entries[:count])
            return 2 + keys + count - 1

        count = len(entries)
        while count and overhead(count) + count * 2 > max_bytes:
            count -= 1
        if count == 0:
            return {}
        content_budget = max_bytes - overhead(count)
        base, extra = divmod(content_budget, count)
        result = {}
        for index, (key, child) in enumerate(entries[:count]):
            allocation = base + (1 if index < extra else 0)
            fitted = _fit_json(child, allocation)
            result[key] = "" if fitted is _NO_FIT else fitted
        return result if (_encode_json(result) is not None and len(_encode_json(result)) <= max_bytes) else {}

    if isinstance(value, list):
        count = min(len(value), max(0, (max_bytes - 1) // 3))
        if count == 0:
            return []
        overhead = 2 + count - 1
        content_budget = max_bytes - overhead
        base, extra = divmod(content_budget, count)
        result = []
        for index, child in enumerate(value[:count]):
            allocation = base + (1 if index < extra else 0)
            fitted = _fit_json(child, allocation)
            result.append("" if fitted is _NO_FIT else fitted)
        return result if (_encode_json(result) is not None and len(_encode_json(result)) <= max_bytes) else []

    for candidate in (None, False, 0, ""):
        candidate_bytes = _encode_json(candidate)
        if candidate_bytes is not None and len(candidate_bytes) <= max_bytes:
            return candidate
    return _NO_FIT


def _sanitize_value(
    value: Any,
    *,
    depth: int = 0,
    seen: set[int] | None = None,
    nodes: list[int] | None = None,
    report: bool = False,
    proposal_content: bool = False,
    approval: bool = False,
) -> Any:
    if nodes is None:
        nodes = [0]
    nodes[0] += 1
    if nodes[0] > _MAX_NODES:
        return "[truncated]"
    if depth > _MAX_DEPTH:
        return "[max-depth]"
    if isinstance(value, Enum):
        value = value.value
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if value.bit_length() <= 512 else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        limit = _MAX_PROPOSAL_TEXT_CHARS if proposal_content else _MAX_TEXT_CHARS
        return _redact_text(_clip_text(value, limit))
    if not isinstance(value, (dict, list, tuple)):
        return "[unsupported]"

    if seen is None:
        seen = set()
    identity = id(value)
    if identity in seen:
        return "[cycle]"
    seen.add(identity)
    try:
        if isinstance(value, dict):
            result = {}
            for index, (key, child) in enumerate(value.items()):
                if index >= _MAX_ITEMS:
                    break
                if not isinstance(key, str):
                    continue
                safe_key = _clip_text(key, _MAX_KEY_CHARS)
                if not safe_key:
                    continue
                child_approval = approval and safe_key == "parameters"
                child_proposal = proposal_content or child_approval or (
                    report and depth == 0 and safe_key == "proposal"
                )
                if _sensitive_key(key, proposal_content=child_proposal):
                    continue
                result[safe_key] = _sanitize_value(
                    child, depth=depth + 1, seen=seen, nodes=nodes,
                    report=report, proposal_content=child_proposal,
                    approval=approval and not child_proposal,
                )
            return result
        return [
            _sanitize_value(
                child, depth=depth + 1, seen=seen, nodes=nodes,
                report=report, proposal_content=proposal_content, approval=approval,
            )
            for child in value[:_MAX_ITEMS]
        ]
    finally:
        seen.remove(identity)


def _sanitize(value: Any, *, report: bool = False, approval: bool = False) -> Any:
    """Detach, redact, and bound a value without modifying the caller's object."""
    try:
        cleaned = _sanitize_value(value, report=report, approval=approval)
    except Exception:
        cleaned = {"sanitization": "failed"}
    try:
        fitted = _fit_json(cleaned, _MAX_JSON_BYTES)
    except Exception:
        fitted = {}
    if fitted is _NO_FIT:
        return None
    encoded = _encode_json(fitted)
    if encoded is None or len(encoded) > _MAX_JSON_BYTES:
        return {}
    return fitted


def _sanitize_mapping(value: Any, *, report: bool = False, approval: bool = False) -> dict[str, Any]:
    sanitized = _sanitize(value, report=report, approval=approval)
    return sanitized if isinstance(sanitized, dict) else {}


def _enum_text(value: Any, enum_type: type[Enum], default: str) -> str:
    try:
        return enum_type(value).value
    except (TypeError, ValueError):
        return default


def _interruption_report(error_code: str = "interrupted") -> dict[str, Any]:
    timeout = error_code == "timeout"
    return {
        "status": "interrupted",
        "error_code": error_code,
        "message": "运行超出时间预算；外部副作用需要核对" if timeout else "运行已中断，需要显式恢复",
        "resume_required": True,
    }


def _failure_report() -> dict[str, Any]:
    return {
        "status": "failed",
        "error_code": "executor_error",
        "message": "执行器执行失败",
    }


def _budget_timeout(budget: dict[str, Any]) -> float | None:
    value = budget.get("timeout_seconds")
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError("timeout_seconds 必须是正有限数")
    return float(value)


class RunRecorder(ToolCallRecorder):
    """Persist the prepare/dispatch/finish boundary without raw tool payloads."""

    def __init__(self, store: AgentStore, run_id: str | RunRecord, owner: str = "") -> None:
        if isinstance(run_id, RunRecord):
            if owner and owner != run_id.owner:
                raise StoreError("运行 owner 不匹配")
            owner = run_id.owner
            run_id = run_id.run_id
        if not isinstance(owner, str) or not owner:
            raise StoreError("owner 必填")
        self.store = store
        self.run_id = run_id
        self.owner = owner

    def _event(self, event_type: str, payload: dict[str, Any]) -> None:
        self.store.append_event(
            self.run_id,
            event_type,
            _sanitize_mapping(payload),
            owner=self.owner,
        )

    def prepare(
        self,
        *,
        tool_name: str,
        tool_revision: str,
        arguments_hash: str,
        operation_id: str,
        step_id: str,
    ) -> str:
        match = _ROUND_RE.fullmatch(step_id) if isinstance(step_id, str) else None
        if match is None:
            raise StoreError("工具步骤必须是 round-N（N 为非负整数）")
        try:
            round_number = int(match.group(1))
        except ValueError:
            raise StoreError("工具步骤编号无效") from None
        step_index = round_number
        step = self.store.get_step(self.run_id, step_id, owner=self.owner)
        if step is None:
            step = self.store.create_step(
                self.run_id,
                step_index,
                "model",
                owner=self.owner,
                step_id=step_id,
            )
        elif step.index != step_index or step.kind != "model":
            raise StoreError("运行步骤身份不匹配")
        step.input_summary = {"round": round_number}
        step.updated_at = time.time()
        self.store.save_step(step, owner=self.owner)

        call = self.store.record_tool_call(
            self.run_id,
            step_id,
            tool_name,
            tool_revision,
            arguments_hash,
            operation_id,
            owner=self.owner,
            status=ToolCallStatus.PREPARED,
        )
        self._event("tool_call_prepared", {
            "call_id": call.call_id,
            "step_id": step_id,
            "tool_name": call.tool_name,
            "tool_revision": call.tool_revision,
            "operation_id": call.operation_id,
            "arguments_hash": call.arguments_hash,
            "status": call.status.value,
        })
        return call.call_id

    def dispatched(self, call_id: str) -> None:
        call = self.store.get_tool_call(self.run_id, call_id, owner=self.owner)
        if call is None or call.status != ToolCallStatus.PREPARED:
            raise StoreError("只有 PREPARED 工具调用可以派发")
        call.status = ToolCallStatus.DISPATCHED
        call.updated_at = time.time()
        try:
            self.store.save_tool_call(call, owner=self.owner)
        except BaseException:
            call.status = ToolCallStatus.PREPARED
            raise
        self._event("tool_call_dispatched", {
            "call_id": call.call_id,
            "step_id": call.step_id,
            "tool_name": call.tool_name,
            "operation_id": call.operation_id,
            "status": call.status.value,
        })

    def finish(self, call_id: str, result: ToolResult) -> None:
        if not isinstance(result, ToolResult):
            raise TypeError("result 必须是 ToolResult")
        call = self.store.get_tool_call(self.run_id, call_id, owner=self.owner)
        if call is None or call.status != ToolCallStatus.DISPATCHED:
            raise StoreError("只有 DISPATCHED 工具调用可以完成")
        result_status = _enum_text(result.status, ToolResultStatus, ToolResultStatus.UNKNOWN.value)
        side_effect = _enum_text(result.side_effect, SideEffect, SideEffect.UNKNOWN.value)
        status = {
            ToolResultStatus.COMPLETED: ToolCallStatus.CONFIRMED,
            ToolResultStatus.FAILED: ToolCallStatus.FAILED,
            ToolResultStatus.DENIED: ToolCallStatus.DENIED,
            ToolResultStatus.TIMEOUT: ToolCallStatus.UNKNOWN,
            ToolResultStatus.UNKNOWN: ToolCallStatus.UNKNOWN,
        }[ToolResultStatus(result_status)]
        if status in {ToolCallStatus.FAILED, ToolCallStatus.DENIED} and side_effect != SideEffect.NONE.value:
            status = ToolCallStatus.UNKNOWN
        summary = _clip_text(result.summary, _MAX_ERROR_CHARS) if isinstance(result.summary, str) else ""
        error_code = result.error_code if isinstance(result.error_code, str) else ""
        if _ERROR_CODE_RE.fullmatch(error_code) is None:
            error_code = ""
        result_summary = _sanitize_mapping({
            "status": result_status,
            "summary": summary,
            "error_code": error_code,
            "side_effect": side_effect,
        })
        call.status = status
        call.result_summary = result_summary
        call.updated_at = time.time()
        self.store.save_tool_call(call, owner=self.owner)
        self._event("tool_call_finished", {
            "call_id": call.call_id,
            "step_id": call.step_id,
            "tool_name": call.tool_name,
            "operation_id": call.operation_id,
            "status": call.status.value,
            "result_summary": result_summary,
        })


class RunSession:
    """Executor-facing handle scoped to one persisted run."""

    def __init__(self, store: AgentStore, run_id: str | RunRecord, owner: str = "") -> None:
        if isinstance(run_id, RunRecord):
            if owner and owner != run_id.owner:
                raise StoreError("运行 owner 不匹配")
            owner = run_id.owner
            run_id = run_id.run_id
        run = store.get_run(run_id, owner=owner)
        if run is None:
            raise StoreError("运行不存在")
        self.run_id = run.run_id
        self.owner = run.owner
        self.store = store
        self.recorder: ToolCallRecorder = RunRecorder(store, run)

    async def emit(self, event: dict[str, Any]) -> int:
        """Append an event, accepting either a flat event or an explicit payload."""
        if not isinstance(event, dict):
            raise TypeError("event 必须是对象")
        event_type = event.get("type", event.get("event_type"))
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("event.type 必填")
        event_type = _clip_text(event_type.strip(), _MAX_EVENT_TYPE_CHARS)
        extras = {
            key: value
            for key, value in event.items()
            if key not in {"type", "event_type", "payload"}
        }
        if "payload" in event:
            payload = event["payload"]
            if isinstance(payload, dict):
                merged = dict(payload)
                merged.update(extras)
                payload = merged
            elif extras:
                payload = {"data": payload, **extras}
        else:
            payload = extras
        sanitized = _sanitize(payload, approval=event_type == "approval")
        if not isinstance(sanitized, dict):
            sanitized = {"data": sanitized}
        return self.store.append_event(
            self.run_id,
            event_type,
            sanitized,
            owner=self.owner,
        )

    def complete_steps(self, status: StepStatus | str) -> list[StepRecord]:
        """Mark unfinished steps and return the records changed by this call."""
        try:
            target = StepStatus(status)
        except (TypeError, ValueError) as error:
            raise StoreError("无效的步骤状态") from error
        changed = []
        for step in self.store.list_steps(self.run_id, owner=self.owner):
            if step.status not in _ACTIVE_STEP_STATUSES:
                continue
            step.status = target
            step.updated_at = time.time()
            self.store.save_step(step, owner=self.owner)
            changed.append(step)
        return changed


class RunManager:
    """Single-process manager for persistent runs and their background tasks."""

    def __init__(self, store: AgentStore) -> None:
        self.store = store
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._started: set[tuple[str, str]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._shutting_down = False

    def _require_loop(self) -> asyncio.AbstractEventLoop:
        if self._shutting_down:
            raise RuntimeError("RunManager 已关闭")
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            raise RuntimeError("必须在运行中的事件循环内提交或恢复运行") from None
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise RuntimeError("RunManager 只能绑定一个事件循环")
        return loop

    @staticmethod
    def _key(owner: str, run_id: str) -> tuple[str, str]:
        return owner, run_id

    def _require_run(self, owner: str, run_id: str) -> RunRecord:
        run = self.store.get_run(run_id, owner=owner)
        if run is None:
            raise StoreError("运行不存在")
        return run

    def _existing_submission(self, owner: str, run_id: str, idempotency_key: str) -> RunRecord | None:
        if run_id:
            existing = self.store.get_run(run_id, owner=owner)
            if existing is not None:
                return existing
        if idempotency_key:
            for existing in self.store.list_runs(owner, limit=200):
                if existing.idempotency_key == idempotency_key:
                    return existing
        return None

    def _has_execution_history(self, run: RunRecord) -> bool:
        events = self.store.read_events(run.run_id, limit=1000, owner=run.owner)
        return any(
            event.get("type") in {
                "run_started", "run_finished", "run_failed", "run_cancelled", "run_interrupted",
            }
            for event in events
        )

    def _start(self, run: RunRecord, executor) -> RunRecord:
        loop = self._require_loop()
        session = RunSession(self.store, run)
        coroutine = self._execute(session, executor)
        try:
            task = loop.create_task(coroutine, name=f"agent-run:{run.owner}:{run.run_id}")
        except BaseException:
            coroutine.close()
            raise
        key = self._key(run.owner, run.run_id)
        self._tasks[key] = task
        self._started.add(key)
        task.add_done_callback(partial(self._task_done, key))
        return run

    def submit(
        self,
        owner,
        entry,
        executor,
        *,
        target=None,
        config_snapshot=None,
        budget=None,
        idempotency_key="",
        run_id="",
    ) -> RunRecord:
        self._require_loop()
        if not callable(executor):
            raise TypeError("executor 必须是可调用对象")
        existing = self._existing_submission(owner, run_id, idempotency_key)
        run = self.store.create_run(
            owner,
            entry,
            target=target,
            config_snapshot=config_snapshot,
            budget=budget,
            idempotency_key=idempotency_key,
            run_id=None if run_id == "" else run_id,
        )
        key = self._key(run.owner, run.run_id)
        if existing is not None or key in self._started or run.status != RunStatus.QUEUED:
            self._started.add(key)
            return run
        if self._has_execution_history(run):
            self._started.add(key)
            return run
        return self._start(run, executor)

    def get(self, owner, run_id) -> RunRecord | None:
        return self.store.get_run(run_id, owner=owner)

    def events(self, owner, run_id, after=0, limit=200) -> list[dict[str, Any]]:
        self._require_run(owner, run_id)
        events = []
        for stored in self.store.read_events(run_id, after=after, limit=limit, owner=owner):
            event = _sanitize_mapping(stored, approval=stored.get("type") == "approval")
            payload = event.get("payload")
            if isinstance(payload, dict):
                # Keep the persistent envelope while preserving the flat SSE
                # fields expected by existing clients.
                flattened = dict(payload)
                flattened.update({key: value for key, value in event.items() if key != "payload"})
                flattened["payload"] = payload
                event = flattened
            events.append(event)
        return events

    def report(self, owner, run_id) -> dict[str, Any]:
        return _sanitize_mapping(self._require_run(owner, run_id).report, report=True)

    def cancel(self, owner, run_id, reason="") -> RunRecord:
        if not isinstance(reason, str):
            raise TypeError("reason 必须是字符串")
        reason = _redact_text(_clip_text(reason, _MAX_ERROR_CHARS))
        run = self._require_run(owner, run_id)
        if run.status in _TERMINAL_RUN_STATUSES or run.status == RunStatus.INTERRUPTED:
            return run
        key = self._key(run.owner, run.run_id)
        task = self._tasks.get(key)
        active = task is not None and not task.done()
        if run.status == RunStatus.CANCELLING:
            if active:
                return run
            return self._mark_cancelled(key)

        previous_status = run.status
        run = self.store.transition_run(
            run.run_id,
            RunStatus.CANCELLING,
            owner=run.owner,
            cancel_reason=reason,
        )
        try:
            self.store.append_event(
                run.run_id,
                "cancel_requested",
                _sanitize_mapping({"reason": reason}),
                owner=run.owner,
            )
        finally:
            if active:
                task.cancel()
        if active:
            return run
        if previous_status == RunStatus.RUNNING:
            run.report = _sanitize_mapping(_interruption_report())
            run.updated_at = time.time()
            self.store.save_run(run)
            RunSession(self.store, run).complete_steps(StepStatus.UNKNOWN)
            self.store.transition_run(run.run_id, RunStatus.INTERRUPTED, owner=run.owner)
            self.store.append_event(
                run.run_id,
                "run_interrupted",
                _sanitize_mapping({"error_code": "interrupted", "resume_required": True}),
                owner=run.owner,
            )
            return self._require_run(run.owner, run.run_id)
        if previous_status == RunStatus.QUEUED:
            self.store.transition_run(run.run_id, RunStatus.CANCELLED, owner=run.owner)
            self.store.append_event(
                run.run_id,
                "run_cancelled",
                _sanitize_mapping({"reason": reason}),
                owner=run.owner,
            )
            return self._require_run(run.owner, run.run_id)
        return self._mark_cancelled(key)

    def resume(self, owner, run_id, executor) -> RunRecord:
        self._require_loop()
        if not callable(executor):
            raise TypeError("executor 必须是可调用对象")
        checked = self.store.assert_resumable(run_id, owner)
        if checked is False:
            raise StoreError("运行不可恢复")
        run = self._require_run(owner, run_id)
        key = self._key(run.owner, run.run_id)
        task = self._tasks.get(key)
        if task is not None and not task.done():
            raise StoreError("运行已有活跃执行器")
        if run.status != RunStatus.INTERRUPTED:
            raise StoreError("只有 INTERRUPTED 运行可以恢复")
        if any(
            call.status in {ToolCallStatus.UNKNOWN, ToolCallStatus.DISPATCHED}
            for call in self.store.list_tool_calls(run.run_id, owner)
        ):
            raise StoreError("存在派发结果未知的工具调用，不能恢复")
        run = self.store.transition_run(run.run_id, RunStatus.QUEUED, owner=run.owner)
        run.cancel_reason = ""
        run.report = {}
        run.updated_at = time.time()
        self.store.save_run(run)
        self.store.append_event(
            run.run_id,
            "run_resumed",
            _sanitize_mapping({"status": RunStatus.QUEUED.value}),
            owner=run.owner,
        )
        return self._start(run, executor)

    async def wait(self, owner, run_id, timeout=None) -> RunRecord:
        if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout < 0
        ):
            raise ValueError("timeout 必须是非负有限数")
        run = self._require_run(owner, run_id)
        key = self._key(run.owner, run.run_id)
        task = self._tasks.get(key)
        if task is None:
            return run
        done, _ = await asyncio.wait({task}, timeout=timeout)
        if not done:
            raise asyncio.TimeoutError
        with suppress(asyncio.CancelledError):
            task.exception()
        current_task = self._tasks.get(key)
        if current_task is None or current_task is task:
            self._finalize_unfinished(key)
        return self._require_run(run.owner, run.run_id)

    async def shutdown(self) -> None:
        self._shutting_down = True
        keys = list(self._tasks)
        current = asyncio.current_task()
        tasks = [task for key, task in self._tasks.items() if task is not current]
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for key in keys:
            self._finalize_unfinished(key)
        self._tasks.clear()

    def _task_done(self, key: tuple[str, str], task: asyncio.Task) -> None:
        with suppress(asyncio.CancelledError):
            task.exception()
        if self._tasks.get(key) is not task:
            return
        self._tasks.pop(key, None)
        try:
            self._finalize_unfinished(key)
        except Exception:
            # The task exception is consumed; a later recovery pass can handle
            # a store that was unavailable while the process was shutting down.
            pass

    def _finalize_unfinished(self, key: tuple[str, str]) -> RunRecord | None:
        owner, run_id = key
        run = self.store.get_run(run_id, owner=owner)
        if run is None:
            return None
        if run.status == RunStatus.CANCELLING:
            return self._mark_cancelled(key)
        if run.status in {RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING_INPUT, RunStatus.WAITING_APPROVAL}:
            return self._mark_interrupted(key)
        return run

    def _mark_cancelled(self, key: tuple[str, str]) -> RunRecord:
        owner, run_id = key
        run = self._require_run(owner, run_id)
        if run.status == RunStatus.QUEUED:
            run = self.store.transition_run(run_id, RunStatus.CANCELLING, owner=owner)
        if run.status != RunStatus.CANCELLING:
            return run
        RunSession(self.store, run).complete_steps(StepStatus.CANCELLED)
        self.store.transition_run(run_id, RunStatus.CANCELLED, owner=owner)
        self.store.append_event(
            run_id,
            "run_cancelled",
            _sanitize_mapping({"reason": run.cancel_reason}),
            owner=owner,
        )
        return self._require_run(owner, run_id)

    def _mark_interrupted(
        self, key: tuple[str, str], *, error_code: str = "interrupted",
    ) -> RunRecord:
        owner, run_id = key
        run = self._require_run(owner, run_id)
        if run.status in {RunStatus.WAITING_INPUT, RunStatus.WAITING_APPROVAL}:
            self.store.transition_run(run_id, RunStatus.QUEUED, owner=owner)
        if run.status in {RunStatus.QUEUED, RunStatus.WAITING_INPUT, RunStatus.WAITING_APPROVAL}:
            self.store.transition_run(run_id, RunStatus.RUNNING, owner=owner)
            run = self._require_run(owner, run_id)
        if run.status != RunStatus.RUNNING:
            return run
        run.report = _sanitize_mapping(_interruption_report(error_code))
        run.updated_at = time.time()
        self.store.save_run(run)
        RunSession(self.store, run).complete_steps(StepStatus.UNKNOWN)
        self.store.transition_run(run_id, RunStatus.INTERRUPTED, owner=owner)
        self.store.append_event(
            run_id,
            "run_interrupted",
            _sanitize_mapping({"error_code": error_code, "resume_required": True}),
            owner=owner,
        )
        return self._require_run(owner, run_id)

    def _mark_failed(self, key: tuple[str, str]) -> RunRecord:
        owner, run_id = key
        run = self._require_run(owner, run_id)
        if run.status != RunStatus.RUNNING:
            return run
        report = _sanitize_mapping(_failure_report())
        run.report = report
        run.updated_at = time.time()
        self.store.save_run(run)
        RunSession(self.store, run).complete_steps(StepStatus.FAILED)
        self.store.transition_run(run_id, RunStatus.FAILED, owner=owner)
        self.store.append_event(
            run_id,
            "run_failed",
            _sanitize_mapping(report),
            owner=owner,
        )
        return self._require_run(owner, run_id)

    async def _execute(self, session: RunSession, executor) -> RunRecord:
        key = self._key(session.owner, session.run_id)
        try:
            self.store.transition_run(session.run_id, RunStatus.RUNNING, owner=session.owner)
            self.store.append_event(
                session.run_id,
                "run_started",
                _sanitize_mapping({"status": RunStatus.RUNNING.value}),
                owner=session.owner,
            )
            timeout = _budget_timeout(self._require_run(session.owner, session.run_id).budget)
            async with asyncio.timeout(timeout):
                outcome = executor(session)
                if not inspect.isawaitable(outcome):
                    raise TypeError("executor 必须返回 awaitable")
                result = await outcome
            if not isinstance(result, dict):
                raise TypeError("executor 必须返回 dict")
            current = self._require_run(session.owner, session.run_id)
            task = asyncio.current_task()
            if (
                current.status == RunStatus.CANCELLING
                or self._shutting_down
                or (task is not None and task.cancelling())
            ):
                raise asyncio.CancelledError
            report = _sanitize_mapping(result, report=True)
            session.complete_steps(StepStatus.COMPLETED)
            current.report = report
            current.updated_at = time.time()
            self.store.save_run(current)
            self.store.transition_run(session.run_id, RunStatus.SUCCEEDED, owner=session.owner)
            self.store.append_event(
                session.run_id,
                "run_finished",
                _sanitize_mapping({"status": RunStatus.SUCCEEDED.value}),
                owner=session.owner,
            )
            return self._require_run(session.owner, session.run_id)
        except TimeoutError:
            current = self._require_run(session.owner, session.run_id)
            if current.status == RunStatus.CANCELLING:
                self._mark_cancelled(key)
            else:
                self._mark_interrupted(key, error_code="timeout")
            return self._require_run(session.owner, session.run_id)
        except asyncio.CancelledError:
            self._finalize_unfinished(key)
            raise
        except Exception:
            current = self._require_run(session.owner, session.run_id)
            task = asyncio.current_task()
            if current.status == RunStatus.CANCELLING:
                self._mark_cancelled(key)
            elif self._shutting_down or (task is not None and task.cancelling()):
                self._mark_interrupted(key)
            else:
                self._mark_failed(key)
            return self._require_run(session.owner, session.run_id)


__all__ = ["RunManager", "RunRecorder", "RunSession"]
