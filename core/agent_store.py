"""Persistent, owner-scoped storage for Agent runs and their audit trail."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, TypeVar

from core.agent_contracts import (
    RunManifest,
    RunRecord,
    RunStatus,
    SideEffect,
    StepRecord,
    StepStatus,
    ToolCallRecord,
    ToolCallStatus,
)
from core.agent_event_bus import AgentEventBus
from core.json_store import atomic_write_json


class StoreError(Exception):
    """A run store operation failed or encountered invalid persisted data."""


_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", re.ASCII)
_OWNER_KEY_RE = re.compile(r"[0-9a-f]{16}", re.ASCII)
_SHA256_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
_MAX_IDEMPOTENCY_KEY = 512
_MAX_EVENT_BYTES = 64 * 1024
_MAX_EVENT_LIMIT = 1000
_TERMINAL_STATUSES = frozenset({
    RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED,
})
_MANIFEST_FIELDS = frozenset({
    "schema_version", "run_id", "owner", "entry", "request_fingerprint",
    "status", "run_hash", "created_at", "updated_at", "published_at",
})


def _reject_json_constant(value: str):
    raise ValueError(f"无效的 JSON 常量: {value}")

# From docs/agent-runtime-development.md. Recovery writes interrupted directly,
# because a process that never started cannot perform a normal transition.
RUN_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.QUEUED: frozenset({RunStatus.RUNNING, RunStatus.CANCELLING}),
    RunStatus.RUNNING: frozenset({
        RunStatus.SUCCEEDED,
        RunStatus.FAILED,
        RunStatus.CANCELLING,
        RunStatus.WAITING_INPUT,
        RunStatus.WAITING_APPROVAL,
        RunStatus.INTERRUPTED,
    }),
    RunStatus.WAITING_INPUT: frozenset({RunStatus.QUEUED, RunStatus.CANCELLING}),
    RunStatus.WAITING_APPROVAL: frozenset({RunStatus.QUEUED, RunStatus.CANCELLING}),
    RunStatus.CANCELLING: frozenset({RunStatus.CANCELLED, RunStatus.INTERRUPTED}),
    RunStatus.INTERRUPTED: frozenset({RunStatus.QUEUED}),
    RunStatus.SUCCEEDED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
}

_Record = TypeVar("_Record", RunRecord, StepRecord, ToolCallRecord)


class AgentStore:
    """File-backed run store. ``root`` is the explicit runtime data root."""

    def __init__(self, root):
        try:
            self.root = Path(root).expanduser().resolve()
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            raise StoreError("无效的运行数据根目录") from error
        self._lock = threading.RLock()
        self.event_bus = AgentEventBus()

    @staticmethod
    def _owner(owner) -> str:
        if not isinstance(owner, str) or not owner.strip():
            raise StoreError("owner 必填")
        return owner

    @staticmethod
    def _owner_key(owner) -> str:
        try:
            return hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        except UnicodeError as error:
            raise StoreError("owner 无效") from error

    @staticmethod
    def _identifier(value, name: str, *, generate: str | None = None) -> str:
        if value is None and generate:
            return f"{generate}_{uuid.uuid4().hex}"
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise StoreError(f"无效的 {name}")
        return value

    @staticmethod
    def _text(value, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise StoreError(f"{name} 必填")
        return value

    @staticmethod
    def _index(value, name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise StoreError(f"无效的 {name}")
        return value

    @staticmethod
    def _json_value(value, name: str):
        try:
            encoded = json.dumps(
                value, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            )
            return json.loads(encoded)
        except (TypeError, ValueError, OverflowError) as error:
            raise StoreError(f"{name} 不是有效 JSON") from error

    @classmethod
    def _mapping(cls, value, name: str, *, optional: bool = False) -> dict[str, Any]:
        if value is None and optional:
            return {}
        if not isinstance(value, dict):
            raise StoreError(f"{name} 必须是 JSON 对象")
        return cls._json_value(value, name)

    @staticmethod
    def _idempotency_key(value) -> str:
        if not isinstance(value, str) or len(value) > _MAX_IDEMPOTENCY_KEY:
            raise StoreError("无效的 idempotency_key")
        return value

    @staticmethod
    def _status(value, enum_type):
        try:
            return value if isinstance(value, enum_type) else enum_type(value)
        except (TypeError, ValueError) as error:
            raise StoreError("无效的记录状态") from error

    @staticmethod
    def _timestamp(value, name: str) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value < 0
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            raise StoreError(f"无效的 {name}")

    @staticmethod
    def _sha256(value, name: str) -> str:
        if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
            raise StoreError(f"无效的 {name}")
        return value

    @classmethod
    def _status_filter(cls, statuses) -> frozenset[RunStatus] | None:
        if statuses is None:
            return None
        if isinstance(statuses, (str, RunStatus)):
            values = [statuses]
        else:
            try:
                values = list(statuses)
            except TypeError as error:
                raise StoreError("无效的状态过滤") from error
        return frozenset(cls._status(value, RunStatus) for value in values)

    @staticmethod
    def _list_limit(value) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 200:
            raise StoreError("limit 必须是 1..200 的整数")
        return value

    @classmethod
    def _cutoff(cls, value) -> float | int:
        cls._timestamp(value, "before")
        return value

    def _checked_path(self, path: Path) -> Path:
        try:
            path.resolve().relative_to(self.root)
        except (OSError, RuntimeError, ValueError) as error:
            raise StoreError("存储路径越界") from error
        return path

    def _owner_directory(self, owner) -> Path:
        owner = self._owner(owner)
        return self._checked_path(self.root / self._owner_key(owner))

    def _run_directory(self, run_id, owner) -> Path:
        run_id = self._identifier(run_id, "run_id")
        return self._checked_path(self._owner_directory(owner) / run_id)

    @staticmethod
    def _read_json(path: Path):
        try:
            value = json.loads(
                path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant,
            )
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, ValueError, RecursionError) as error:
            raise StoreError(f"JSON 损坏: {path.name}") from error
        if not isinstance(value, dict):
            raise StoreError(f"JSON 记录必须是对象: {path.name}")
        return value

    def _write_json(self, path: Path, value: dict[str, Any]) -> None:
        path = self._checked_path(path)
        try:
            atomic_write_json(path, value, ensure_ascii=False, allow_nan=False)
        except (OSError, TypeError, ValueError, OverflowError) as error:
            raise StoreError(f"无法写入 JSON: {path.name}") from error

    @staticmethod
    def _coerce_record(value, record_type: type[_Record]) -> _Record:
        if isinstance(value, record_type):
            record = copy.copy(value)
        elif isinstance(value, dict):
            try:
                record = record_type.from_dict(value)
            except (TypeError, ValueError, KeyError, RecursionError) as error:
                raise StoreError("无效的记录") from error
        else:
            raise StoreError(f"需要 {record_type.__name__} 记录")
        return record

    @classmethod
    def _validate_run_record(cls, record: RunRecord) -> RunRecord:
        record.owner = cls._owner(record.owner)
        record.run_id = cls._identifier(record.run_id, "run_id")
        record.entry = cls._text(record.entry, "entry")
        record.status = cls._status(record.status, RunStatus)
        record.idempotency_key = cls._idempotency_key(record.idempotency_key)
        if not isinstance(record.cancel_reason, str):
            raise StoreError("cancel_reason 必须是字符串")
        for name in ("target", "config_snapshot", "budget", "report"):
            setattr(record, name, cls._mapping(getattr(record, name), name))
        for name in ("created_at", "updated_at"):
            cls._timestamp(getattr(record, name), name)
        return record

    @classmethod
    def _validate_step_record(cls, record: StepRecord) -> StepRecord:
        record.run_id = cls._identifier(record.run_id, "run_id")
        record.step_id = cls._identifier(record.step_id, "step_id")
        record.index = cls._index(record.index, "index")
        record.kind = cls._text(record.kind, "kind")
        record.status = cls._status(record.status, StepStatus)
        record.retry_count = cls._index(record.retry_count, "retry_count")
        if not isinstance(record.error_code, str):
            raise StoreError("error_code 必须是字符串")
        for name in ("input_summary", "output_summary"):
            setattr(record, name, cls._mapping(getattr(record, name), name))
        for name in ("created_at", "updated_at"):
            cls._timestamp(getattr(record, name), name)
        return record

    @classmethod
    def _validate_tool_call_record(cls, record: ToolCallRecord) -> ToolCallRecord:
        for name in ("run_id", "step_id", "call_id", "operation_id"):
            setattr(record, name, cls._identifier(getattr(record, name), name))
        for name in ("tool_name", "tool_revision", "arguments_hash"):
            setattr(record, name, cls._text(getattr(record, name), name))
        record.status = cls._status(record.status, ToolCallStatus)
        record.result_summary = cls._mapping(record.result_summary, "result_summary")
        for name in ("created_at", "updated_at"):
            cls._timestamp(getattr(record, name), name)
        return record

    def _read_run(self, directory: Path, run_id, owner=None) -> tuple[RunRecord | None, bytes | None]:
        path = self._checked_path(directory / "run.json")
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None, None
        except OSError as error:
            raise StoreError("无法读取运行记录") from error
        try:
            value = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
            if not isinstance(value, dict):
                raise ValueError("运行记录必须是对象")
            record = RunRecord.from_dict(value)
        except (UnicodeError, ValueError, TypeError, KeyError, RecursionError) as error:
            raise StoreError("运行记录损坏") from error
        try:
            self._validate_run_record(record)
            stored_owner = record.owner
        except StoreError as error:
            raise StoreError("运行记录身份损坏") from error
        if record.run_id != run_id or (owner is not None and stored_owner != owner):
            raise StoreError("运行记录身份不匹配")
        if self._owner_key(stored_owner) != directory.parent.name:
            raise StoreError("运行记录 owner 不匹配")
        return record, raw

    def _read_manifest(self, directory: Path) -> tuple[RunManifest | None, str]:
        value = self._read_json(self._checked_path(directory / "manifest.json"))
        if value is None:
            return None, "missing"
        if not _MANIFEST_FIELDS.issubset(value):
            raise StoreError("运行清单字段缺失")
        try:
            manifest = RunManifest.from_dict(value)
        except (TypeError, ValueError, KeyError, RecursionError) as error:
            raise StoreError("运行清单损坏") from error
        try:
            if (
                isinstance(manifest.schema_version, bool)
                or not isinstance(manifest.schema_version, int)
                or manifest.schema_version != 1
            ):
                raise StoreError("不支持的运行清单版本")
            self._identifier(manifest.run_id, "run_id")
            self._owner(manifest.owner)
            self._text(manifest.entry, "entry")
            self._sha256(manifest.request_fingerprint, "request_fingerprint")
            self._sha256(manifest.run_hash, "run_hash")
            self._status(manifest.status, RunStatus)
            for name in ("created_at", "updated_at", "published_at"):
                self._timestamp(getattr(manifest, name), name)
        except StoreError:
            raise
        return manifest, "present"

    def _manifest_state(
        self, directory: Path, record: RunRecord, run_bytes: bytes,
    ) -> tuple[RunManifest | None, str]:
        manifest, state = self._read_manifest(directory)
        if manifest is None:
            return None, state
        expected_fingerprint = self._request_fingerprint(
            record.entry, record.target, record.config_snapshot, record.budget,
        )
        if (
            manifest.run_id != record.run_id
            or manifest.owner != record.owner
            or manifest.entry != record.entry
            or manifest.request_fingerprint != expected_fingerprint
        ):
            raise StoreError("运行清单身份不匹配")
        if (
            manifest.run_hash != hashlib.sha256(run_bytes).hexdigest()
            or manifest.status != record.status
            or manifest.created_at != record.created_at
            or manifest.updated_at != record.updated_at
        ):
            return manifest, "stale"
        return manifest, "current"

    def _require_current_manifest(
        self, directory: Path, record: RunRecord, run_bytes: bytes,
    ) -> RunManifest:
        manifest, state = self._manifest_state(directory, record, run_bytes)
        if state != "current":
            raise StoreError("运行清单缺失或过期")
        return manifest

    def _publish_manifest(
        self, directory: Path, record: RunRecord, run_bytes: bytes,
    ) -> RunManifest:
        manifest = RunManifest(
            schema_version=1,
            run_id=record.run_id,
            owner=record.owner,
            entry=record.entry,
            request_fingerprint=self._request_fingerprint(
                record.entry, record.target, record.config_snapshot, record.budget,
            ),
            status=record.status,
            run_hash=hashlib.sha256(run_bytes).hexdigest(),
            created_at=record.created_at,
            updated_at=record.updated_at,
            published_at=time.time(),
        )
        self._write_json(self._checked_path(directory / "manifest.json"), manifest.to_dict())
        return manifest

    def _write_run(self, directory: Path, record: RunRecord) -> None:
        path = self._checked_path(directory / "run.json")
        self._write_json(path, record.to_dict())
        try:
            raw = path.read_bytes()
        except OSError as error:
            raise StoreError("无法读取已写入的运行记录") from error
        self._publish_manifest(directory, record, raw)

    def _load_run(self, directory: Path, run_id, owner=None) -> RunRecord | None:
        record, raw = self._read_run(directory, run_id, owner)
        if record is None:
            return None
        self._require_current_manifest(directory, record, raw)
        return record

    def _load_step(self, path: Path, run_id, step_id) -> StepRecord | None:
        value = self._read_json(self._checked_path(path))
        if value is None:
            return None
        try:
            record = StepRecord.from_dict(value)
            self._validate_step_record(record)
        except StoreError:
            raise
        except (TypeError, ValueError, KeyError, RecursionError) as error:
            raise StoreError("步骤记录损坏") from error
        if record.run_id != run_id or record.step_id != step_id:
            raise StoreError("步骤记录身份不匹配")
        return record

    def _load_tool_call(self, path: Path, run_id, call_id) -> ToolCallRecord | None:
        value = self._read_json(self._checked_path(path))
        if value is None:
            return None
        try:
            record = ToolCallRecord.from_dict(value)
            self._validate_tool_call_record(record)
        except StoreError:
            raise
        except (TypeError, ValueError, KeyError, RecursionError) as error:
            raise StoreError("工具调用记录损坏") from error
        if record.run_id != run_id or record.call_id != call_id:
            raise StoreError("工具调用记录身份不匹配")
        return record

    def _owner_directories(self, owner=None) -> list[Path]:
        if owner is not None:
            directory = self._owner_directory(owner)
            return [directory] if directory.is_dir() else []
        if not self.root.exists():
            return []
        if not self.root.is_dir():
            raise StoreError("运行数据根目录不是目录")
        try:
            entries = sorted(self.root.iterdir(), key=lambda path: path.name)
        except OSError as error:
            raise StoreError("无法扫描运行数据根目录") from error
        return [
            self._checked_path(entry) for entry in entries
            if entry.is_dir() and _OWNER_KEY_RE.fullmatch(entry.name)
        ]

    def _run_directories(self, owner=None) -> list[Path]:
        directories = []
        for owner_directory in self._owner_directories(owner):
            try:
                entries = sorted(owner_directory.iterdir(), key=lambda path: path.name)
            except FileNotFoundError:
                continue
            except OSError as error:
                raise StoreError("无法扫描 owner 运行目录") from error
            for entry in entries:
                if not entry.is_dir():
                    continue
                if not _ID_RE.fullmatch(entry.name):
                    raise StoreError("运行目录 ID 非法")
                directories.append(self._checked_path(entry))
        return directories

    def _find_run(self, run_id, owner=None):
        run_id = self._identifier(run_id, "run_id")
        if owner is not None:
            directory = self._run_directory(run_id, owner)
            record = self._load_run(directory, run_id, owner)
            if record is None and directory.exists():
                raise StoreError("运行目录缺少 run.json")
            return (record, directory, owner) if record is not None else None

        matches = []
        for directory in self._run_directories():
            record = self._load_run(directory, run_id)
            if record is None:
                raise StoreError("运行目录缺少 run.json")
            matches.append((record, directory, record.owner))
        if len(matches) > 1:
            raise StoreError("run_id 在多个 owner 下重复，必须指定 owner")
        return matches[0] if matches else None

    def _require_run(self, run_id, owner=None):
        found = self._find_run(run_id, owner)
        if found is None:
            raise StoreError("运行不存在")
        return found

    @staticmethod
    def _request_fingerprint(entry, target, config_snapshot, budget) -> str:
        value = json.dumps(
            [entry, target, config_snapshot, budget],
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        try:
            return hashlib.sha256(value.encode("utf-8")).hexdigest()
        except UnicodeError as error:
            raise StoreError("请求不是有效 UTF-8") from error

    def _create_layout(self, directory: Path) -> None:
        try:
            directory.mkdir(parents=True, exist_ok=False)
            (directory / "steps").mkdir()
            (directory / "tool-calls").mkdir()
        except OSError as error:
            raise StoreError("无法创建运行目录") from error

    def create_run(
        self, owner, entry, target=None, config_snapshot=None, budget=None,
        idempotency_key="", run_id=None,
    ) -> RunRecord:
        owner = self._owner(owner)
        entry = self._text(entry, "entry")
        target = self._mapping(target, "target", optional=True)
        config_snapshot = self._mapping(config_snapshot, "config_snapshot", optional=True)
        budget = self._mapping(budget, "budget", optional=True)
        idempotency_key = self._idempotency_key(idempotency_key)
        run_id = self._identifier(run_id, "run_id", generate="run")
        fingerprint = self._request_fingerprint(entry, target, config_snapshot, budget)

        with self._lock:
            if idempotency_key:
                matches = []
                for directory in self._run_directories(owner):
                    existing, raw = self._read_run(directory, directory.name, owner)
                    if existing is None:
                        raise StoreError("运行目录缺少 run.json")
                    if existing.idempotency_key == idempotency_key:
                        matches.append(existing)
                    else:
                        self._require_current_manifest(directory, existing, raw)
                if len(matches) > 1:
                    raise StoreError("幂等键对应多条运行记录")
                if matches:
                    existing = matches[0]
                    existing_fingerprint = self._request_fingerprint(
                        existing.entry, existing.target, existing.config_snapshot, existing.budget,
                    )
                    if existing_fingerprint != fingerprint:
                        raise StoreError("幂等键已用于不同请求")
                    return self.validate_run(existing.run_id, owner, repair_manifest=True)

            directory = self._run_directory(run_id, owner)
            if directory.exists():
                self._load_run(directory, run_id, owner)
                raise StoreError("run_id 已存在")
            now = time.time()
            record = RunRecord(
                run_id=run_id,
                owner=owner,
                entry=entry,
                target=target,
                config_snapshot=config_snapshot,
                budget=budget,
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
            self._create_layout(directory)
            self._write_run(directory, record)
            return record

    def get_run(self, run_id, owner=None) -> RunRecord | None:
        with self._lock:
            found = self._find_run(run_id, owner)
            return found[0] if found is not None else None

    def get_manifest(self, run_id, owner) -> RunManifest | None:
        owner = self._owner(owner)
        run_id = self._identifier(run_id, "run_id")
        with self._lock:
            directory = self._run_directory(run_id, owner)
            record, raw = self._read_run(directory, run_id, owner)
            if record is None:
                return None
            manifest, state = self._manifest_state(directory, record, raw)
            if state == "missing":
                return None
            if state != "current":
                raise StoreError("运行清单过期")
            return manifest

    def _validate_run_at(
        self, directory: Path, run_id, owner=None, *, repair_manifest: bool,
    ) -> tuple[RunRecord, list[StepRecord], list[ToolCallRecord]]:
        record, raw = self._read_run(directory, run_id, owner)
        if record is None:
            raise StoreError("运行目录缺少 run.json")
        steps, calls = self._audit_run(directory, record)
        _, state = self._manifest_state(directory, record, raw)
        if state != "current":
            if not repair_manifest or state not in {"missing", "stale"}:
                raise StoreError("运行清单缺失或过期")
            self._publish_manifest(directory, record, raw)
        return record, steps, calls

    def validate_run(self, run_id, owner, *, repair_manifest=False) -> RunRecord:
        owner = self._owner(owner)
        run_id = self._identifier(run_id, "run_id")
        if not isinstance(repair_manifest, bool):
            raise StoreError("repair_manifest 必须是布尔值")
        with self._lock:
            directory = self._run_directory(run_id, owner)
            return self._validate_run_at(
                directory, run_id, owner, repair_manifest=repair_manifest,
            )[0]

    def _collect_runs(
        self, owner, statuses=None,
    ) -> list[RunRecord]:
        owner = self._owner(owner)
        selected = self._status_filter(statuses)
        records = []
        for directory in self._run_directories(owner):
            record = self._load_run(directory, directory.name, owner)
            if record is None:
                raise StoreError("运行目录缺少 run.json")
            if selected is None or record.status in selected:
                records.append(record)
        return sorted(records, key=lambda record: (-record.created_at, record.run_id))

    def list_runs(self, owner, *, statuses=None, limit=50) -> list[RunRecord]:
        owner = self._owner(owner)
        limit = self._list_limit(limit)
        with self._lock:
            return self._collect_runs(owner, statuses)[:limit]

    def save_run(self, run) -> RunRecord:
        record = self._validate_run_record(self._coerce_record(run, RunRecord))

        with self._lock:
            directory = self._run_directory(record.run_id, record.owner)
            if self._load_run(directory, record.run_id, record.owner) is None:
                if self._find_run(record.run_id) is not None:
                    raise StoreError("run_id 已属于其他 owner")
                if directory.exists():
                    raise StoreError("运行目录缺少 run.json")
                self._create_layout(directory)
            self._write_run(directory, record)
        return record

    def transition_run(
        self, run_id, new_status, owner=None, cancel_reason="",
    ) -> RunRecord:
        target = self._status(new_status, RunStatus)
        if not isinstance(cancel_reason, str):
            raise StoreError("cancel_reason 必须是字符串")
        with self._lock:
            record, directory, _ = self._require_run(run_id, owner)
            if target not in RUN_TRANSITIONS.get(record.status, frozenset()):
                raise StoreError(f"非法运行状态迁移: {record.status.value} -> {target.value}")
            record.status = target
            if cancel_reason:
                record.cancel_reason = cancel_reason
            record.updated_at = time.time()
            self._write_run(directory, record)
            return record

    def create_step(
        self, run_id, index, kind, owner=None, step_id=None,
    ) -> StepRecord:
        run_id = self._identifier(run_id, "run_id")
        index = self._index(index, "index")
        kind = self._text(kind, "kind")
        step_id = self._identifier(step_id, "step_id", generate="step")
        with self._lock:
            _, directory, _ = self._require_run(run_id, owner)
            path = self._checked_path(directory / "steps" / f"{step_id}.json")
            if self._load_step(path, run_id, step_id) is not None:
                raise StoreError("step_id 已存在")
            now = time.time()
            record = StepRecord(
                step_id=step_id, run_id=run_id, index=index, kind=kind,
                created_at=now, updated_at=now,
            )
            self._write_json(path, record.to_dict())
            return record

    def get_step(self, run_id, step_id, owner=None) -> StepRecord | None:
        run_id = self._identifier(run_id, "run_id")
        step_id = self._identifier(step_id, "step_id")
        with self._lock:
            found = self._find_run(run_id, owner)
            if found is None:
                return None
            directory = found[1]
            path = self._checked_path(directory / "steps" / f"{step_id}.json")
            return self._load_step(path, run_id, step_id)

    def _record_files(self, directory: Path) -> list[Path]:
        directory = self._checked_path(directory)
        if not directory.exists():
            return []
        if not directory.is_dir():
            raise StoreError("记录目录无效")
        try:
            entries = sorted(directory.iterdir(), key=lambda path: path.name)
        except OSError as error:
            raise StoreError("无法扫描记录目录") from error
        return [
            self._checked_path(path) for path in entries
            if path.suffix == ".json" and not path.name.startswith(".")
        ]

    def _list_steps(self, directory: Path, run_id) -> list[StepRecord]:
        records = []
        for path in self._record_files(directory / "steps"):
            step_id = self._identifier(path.stem, "step_id")
            record = self._load_step(path, run_id, step_id)
            if record is not None:
                records.append(record)
        return sorted(records, key=lambda record: (record.index, record.step_id))

    def list_steps(self, run_id, owner=None) -> list[StepRecord]:
        run_id = self._identifier(run_id, "run_id")
        with self._lock:
            found = self._find_run(run_id, owner)
            if found is None:
                return []
            return self._list_steps(found[1], run_id)

    def save_step(self, step, owner=None) -> StepRecord:
        record = self._validate_step_record(self._coerce_record(step, StepRecord))

        with self._lock:
            _, directory, _ = self._require_run(record.run_id, owner)
            path = self._checked_path(directory / "steps" / f"{record.step_id}.json")
            self._load_step(path, record.run_id, record.step_id)
            self._write_json(path, record.to_dict())
        return record

    def record_tool_call(
        self, run_id, step_id, tool_name, tool_revision, arguments_hash,
        operation_id, owner=None, call_id=None,
        status=ToolCallStatus.PREPARED, result_summary=None,
    ) -> ToolCallRecord:
        run_id = self._identifier(run_id, "run_id")
        step_id = self._identifier(step_id, "step_id")
        call_id = self._identifier(call_id, "call_id", generate="call")
        operation_id = self._identifier(operation_id, "operation_id")
        tool_name = self._text(tool_name, "tool_name")
        tool_revision = self._text(tool_revision, "tool_revision")
        arguments_hash = self._text(arguments_hash, "arguments_hash")
        status = self._status(status, ToolCallStatus)
        result_summary = self._mapping(result_summary, "result_summary", optional=True)

        with self._lock:
            _, directory, _ = self._require_run(run_id, owner)
            step_path = self._checked_path(directory / "steps" / f"{step_id}.json")
            if self._load_step(step_path, run_id, step_id) is None:
                raise StoreError("步骤不存在")
            path = self._checked_path(directory / "tool-calls" / f"{call_id}.json")
            if self._load_tool_call(path, run_id, call_id) is not None:
                raise StoreError("call_id 已存在")
            now = time.time()
            record = ToolCallRecord(
                call_id=call_id,
                run_id=run_id,
                step_id=step_id,
                tool_name=tool_name,
                tool_revision=tool_revision,
                arguments_hash=arguments_hash,
                operation_id=operation_id,
                status=status,
                result_summary=result_summary,
                created_at=now,
                updated_at=now,
            )
            self._write_json(path, record.to_dict())
            return record

    def get_tool_call(self, run_id, call_id, owner=None) -> ToolCallRecord | None:
        run_id = self._identifier(run_id, "run_id")
        call_id = self._identifier(call_id, "call_id")
        with self._lock:
            found = self._find_run(run_id, owner)
            if found is None:
                return None
            path = self._checked_path(found[1] / "tool-calls" / f"{call_id}.json")
            return self._load_tool_call(path, run_id, call_id)

    def list_tool_calls(self, run_id, owner) -> list[ToolCallRecord]:
        run_id = self._identifier(run_id, "run_id")
        owner = self._owner(owner)
        with self._lock:
            found = self._find_run(run_id, owner)
            if found is None:
                return []
            return self._list_tool_calls(found[1], run_id)

    def save_tool_call(self, call, owner=None) -> ToolCallRecord:
        record = self._validate_tool_call_record(self._coerce_record(call, ToolCallRecord))

        with self._lock:
            _, directory, _ = self._require_run(record.run_id, owner)
            step_path = self._checked_path(directory / "steps" / f"{record.step_id}.json")
            if self._load_step(step_path, record.run_id, record.step_id) is None:
                raise StoreError("步骤不存在")
            path = self._checked_path(directory / "tool-calls" / f"{record.call_id}.json")
            self._load_tool_call(path, record.run_id, record.call_id)
            self._write_json(path, record.to_dict())
        return record

    def _scan_events(
        self, path: Path, run_id, after: int, limit: int,
    ) -> tuple[list[dict[str, Any]], int]:
        self._checked_path(path)
        if not path.exists():
            return [], 0
        events = []
        cursor = 0
        try:
            with path.open("rb") as stream:
                while True:
                    raw = stream.readline(_MAX_EVENT_BYTES + 1)
                    if not raw:
                        break
                    cursor += 1
                    if len(raw) > _MAX_EVENT_BYTES or not raw.endswith(b"\n"):
                        raise StoreError("事件文件损坏或单条事件超限")
                    raw = raw[:-1]
                    if raw.endswith(b"\r"):
                        raw = raw[:-1]
                    try:
                        event = json.loads(
                            raw.decode("utf-8"), parse_constant=_reject_json_constant,
                        )
                    except (UnicodeError, ValueError, RecursionError) as error:
                        raise StoreError("事件 JSON 损坏") from error
                    if not isinstance(event, dict):
                        raise StoreError("事件必须是 JSON 对象")
                    event_cursor = event.get("cursor")
                    if (
                        isinstance(event_cursor, bool)
                        or not isinstance(event_cursor, int)
                        or event_cursor != cursor
                    ):
                        raise StoreError("事件游标不连续")
                    if "run_id" in event and event["run_id"] != run_id:
                        raise StoreError("事件 run_id 不匹配")
                    if cursor > after and len(events) < limit:
                        events.append(event)
        except FileNotFoundError:
            return [], 0
        except OSError as error:
            raise StoreError("无法读取事件文件") from error
        return events, cursor

    def append_event(self, run_id, event_type, payload=None, owner=None) -> int:
        run_id = self._identifier(run_id, "run_id")
        event_type = self._text(event_type, "event_type")
        payload = self._json_value({} if payload is None else payload, "payload")
        with self._lock:
            run, directory, _ = self._require_run(run_id, owner)
            path = self._checked_path(directory / "events.ndjson")
            _, cursor = self._scan_events(path, run_id, after=2**63 - 1, limit=0)
            event = {
                "cursor": cursor + 1,
                "run_id": run_id,
                "type": event_type,
                "created_at": time.time(),
                "payload": payload,
            }
            try:
                line = json.dumps(
                    event, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
                ).encode("utf-8") + b"\n"
            except (TypeError, ValueError, OverflowError) as error:
                raise StoreError("事件不是有效 JSON") from error
            if len(line) > _MAX_EVENT_BYTES:
                raise StoreError("单条事件超过大小限制")
            try:
                with path.open("ab") as stream:
                    stream.write(line)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError as error:
                raise StoreError("无法追加事件") from error
            self.event_bus.publish('run', 'run_updated', run_id, owner=run.owner, cursor=event['cursor'])
            return cursor + 1

    def read_events(
        self, run_id, after=0, limit=200, owner=None,
    ) -> list[dict[str, Any]]:
        run_id = self._identifier(run_id, "run_id")
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise StoreError("after 必须是非负整数")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise StoreError("limit 必须是非负整数")
        limit = min(limit, _MAX_EVENT_LIMIT)
        with self._lock:
            _, directory, _ = self._require_run(run_id, owner)
            events, _ = self._scan_events(
                self._checked_path(directory / "events.ndjson"), run_id, after, limit,
            )
            return events

    def _list_tool_calls(self, directory: Path, run_id) -> list[ToolCallRecord]:
        records = []
        for path in self._record_files(directory / "tool-calls"):
            call_id = self._identifier(path.stem, "call_id")
            record = self._load_tool_call(path, run_id, call_id)
            if record is not None:
                records.append(record)
        return sorted(records, key=lambda record: (record.created_at, record.call_id))

    def _audit_run(
        self, directory: Path, record: RunRecord,
    ) -> tuple[list[StepRecord], list[ToolCallRecord]]:
        for name in ("steps", "tool-calls"):
            path = self._checked_path(directory / name)
            if not path.is_dir():
                raise StoreError("运行记录目录缺失")
        steps = self._list_steps(directory, record.run_id)
        calls = self._list_tool_calls(directory, record.run_id)
        step_ids = {step.step_id for step in steps}
        if any(call.step_id not in step_ids for call in calls):
            raise StoreError("工具调用引用的步骤不存在")
        self._scan_events(
            self._checked_path(directory / "events.ndjson"),
            record.run_id, after=0, limit=0,
        )
        return steps, calls

    def assert_resumable(self, run_id, owner) -> RunRecord:
        owner = self._owner(owner)
        run_id = self._identifier(run_id, "run_id")
        with self._lock:
            record, steps, calls = self._validate_run_at(
                self._run_directory(run_id, owner), run_id, owner,
                repair_manifest=False,
            )
            if record.status != RunStatus.INTERRUPTED:
                raise StoreError("只有 INTERRUPTED 运行可恢复")
            if any(
                call.status in {ToolCallStatus.DISPATCHED, ToolCallStatus.UNKNOWN}
                or (
                    call.status in {ToolCallStatus.FAILED, ToolCallStatus.DENIED}
                    and call.result_summary.get("side_effect") != SideEffect.NONE.value
                )
                for call in calls
            ):
                raise StoreError("存在未确认或副作用未知的工具调用")
            if any(step.status == StepStatus.RUNNING for step in steps):
                raise StoreError("存在运行中的步骤")
            return record

    def list_expired_runs(self, owner, *, before, statuses=None) -> list[RunRecord]:
        owner = self._owner(owner)
        before = self._cutoff(before)
        with self._lock:
            return [
                record for record in self._collect_runs(owner, statuses)
                if record.created_at < before
            ]

    def _deletion_directory(self, run_id, owner) -> Path:
        owner = self._owner(owner)
        run_id = self._identifier(run_id, "run_id")
        expected = self.root / self._owner_key(owner) / run_id
        directory = self._checked_path(expected)
        try:
            resolved = expected.resolve(strict=True)
            resolved.relative_to(self.root)
            owner_directory = (self.root / self._owner_key(owner)).resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as error:
            raise StoreError("删除路径越界") from error
        if (
            resolved == self.root
            or resolved.parent != owner_directory
            or resolved.name != run_id
            or os.path.normcase(str(resolved)) != os.path.normcase(str(expected.absolute()))
            or resolved.is_symlink()
            or not resolved.is_dir()
        ):
            raise StoreError("删除路径校验失败")
        return directory

    def prune_runs(
        self, owner, *, before, statuses=None, dry_run=True,
    ) -> list[str]:
        owner = self._owner(owner)
        before = self._cutoff(before)
        if not isinstance(dry_run, bool):
            raise StoreError("dry_run 必须是布尔值")
        selected = self._status_filter(statuses)
        allowed = _TERMINAL_STATUSES if selected is None else selected & _TERMINAL_STATUSES
        if not allowed:
            return []
        deleted = []
        with self._lock:
            candidates = self.list_expired_runs(owner, before=before, statuses=allowed)
            for candidate in candidates:
                self._deletion_directory(candidate.run_id, owner)
                current = self.validate_run(candidate.run_id, owner)
                if current.status not in allowed or current.created_at >= before:
                    continue
                directory = self._deletion_directory(candidate.run_id, owner)
                if not dry_run:
                    try:
                        shutil.rmtree(directory)
                    except OSError as error:
                        raise StoreError("无法删除运行目录") from error
                deleted.append(current.run_id)
        return deleted

    def recover_interrupted(self, owner=None) -> list[RunRecord]:
        """Mark restart leftovers without replaying dispatched side effects."""
        if owner is not None:
            owner = self._owner(owner)
        recovered = []
        with self._lock:
            prepared = []
            for directory in self._run_directories(owner):
                record, _, calls = self._validate_run_at(
                    directory, directory.name, owner, repair_manifest=True,
                )
                prepared.append((record, directory, calls))

            now = time.time()
            for record, directory, calls in prepared:
                dispatched = [call for call in calls if call.status == ToolCallStatus.DISPATCHED]
                for call in dispatched:
                    call.status = ToolCallStatus.UNKNOWN
                    call.updated_at = now
                    call.result_summary = {'status': 'unknown', 'error_code': 'process_interrupted',
                                           'summary': '进程中断，工具执行结果待核对', 'side_effect': 'unknown'}
                    path = directory / 'tool-calls' / f'{call.call_id}.json'
                    self._write_json(path, call.to_dict())

                changed = False
                if record.status in {RunStatus.QUEUED, RunStatus.RUNNING}:
                    record.status = RunStatus.INTERRUPTED
                    record.updated_at = now
                    record.report.update(error_code='process_interrupted', resume_required=True)
                    changed = True
                elif record.status == RunStatus.CANCELLING:
                    record.status = RunStatus.CANCELLED
                    record.updated_at = now
                    changed = True
                if changed:
                    self._write_run(directory, record)
                    recovered.append(record)
                    event_type = 'run_interrupted' if record.status is RunStatus.INTERRUPTED else 'run_cancelled'
                    self.append_event(record.run_id, event_type, {
                        'status': record.status.value, 'reason': 'process_interrupted',
                        'unconfirmed_calls': sum(call.status is ToolCallStatus.UNKNOWN for call in calls),
                    }, owner=record.owner)
        return recovered
