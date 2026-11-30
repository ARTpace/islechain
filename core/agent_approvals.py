"""Persistent, owner-scoped, single-use approvals for Agent tool calls."""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from core.agent_contracts import Approval, RiskLevel, RunRecord
from core.json_store import atomic_write_json


_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", re.ASCII)
_ARGUMENTS_HASH_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)

_ERROR_MESSAGES = {
    "invalid_approval": "审批记录或参数无效",
    "approval_not_found": "审批记录不存在",
    "approval_exists": "审批 ID 已存在",
    "run_not_found": "运行记录不存在",
    "owner_mismatch": "审批或运行记录的 owner 不匹配",
    "store_corrupt": "审批存储记录损坏",
    "path_invalid": "审批存储路径无效",
    "write_failed": "审批记录写入失败",
}


class ApprovalError(Exception):
    """A safe, stable error raised by approval storage operations."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or _ERROR_MESSAGES.get(code, "审批存储操作失败"))


class ApprovalStore:
    """File-backed approvals with atomic, single-instance consumption.

    The lock covers the complete read/compare/write transaction. As required for
    the first runtime version, separate processes or store instances do not share
    a file lock and must not be used to coordinate concurrent consumption.
    """

    def __init__(self, root) -> None:
        try:
            self.root = Path(root).expanduser().resolve()
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ApprovalError("path_invalid") from None
        if self.root.exists() and not self.root.is_dir():
            raise ApprovalError("path_invalid")
        self._lock = threading.RLock()

    @staticmethod
    def _owner(owner) -> str:
        if not isinstance(owner, str) or not owner.strip():
            raise ApprovalError("invalid_approval", "owner 必填")
        return owner

    @staticmethod
    def _owner_key(owner: str) -> str:
        try:
            return hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        except UnicodeError:
            raise ApprovalError("invalid_approval", "owner 无效") from None

    @staticmethod
    def _identifier(value, name: str) -> str:
        if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
            raise ApprovalError("path_invalid", f"无效的 {name}")
        return value

    @staticmethod
    def _text(value, name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ApprovalError("invalid_approval", f"{name} 必填")
        return value

    @staticmethod
    def _timestamp(value, name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ApprovalError("invalid_approval", f"无效的 {name}")
        if isinstance(value, float) and not math.isfinite(value):
            raise ApprovalError("invalid_approval", f"无效的 {name}")

    @classmethod
    def _validate_approval(cls, approval) -> Approval:
        if not isinstance(approval, Approval):
            raise ApprovalError("invalid_approval", "需要 Approval 记录")
        for name in ("approval_id", "run_id", "step_id"):
            cls._identifier(getattr(approval, name), name)
        for name in ("owner", "tool_name", "tool_revision"):
            cls._text(getattr(approval, name), name)
        cls._owner_key(approval.owner)
        if not isinstance(approval.risk, RiskLevel):
            raise ApprovalError("invalid_approval", "无效的 risk")
        if (
            not isinstance(approval.arguments_hash, str)
            or _ARGUMENTS_HASH_RE.fullmatch(approval.arguments_hash) is None
        ):
            raise ApprovalError("invalid_approval", "无效的 arguments_hash")
        for name in ("granted", "remember", "consumed"):
            if not isinstance(getattr(approval, name), bool):
                raise ApprovalError("invalid_approval", f"无效的 {name}")
        for name in ("expires_at", "created_at", "decided_at", "consumed_at"):
            cls._timestamp(getattr(approval, name), name)
        return approval

    def _checked_path(self, path: Path) -> Path:
        try:
            resolved = path.resolve()
            resolved.relative_to(self.root)
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ApprovalError("path_invalid", "审批存储路径越界") from None
        return resolved

    def _owner_directory(self, owner) -> Path:
        owner = self._owner(owner)
        return self._checked_path(self.root / self._owner_key(owner))

    def _run_directory(self, run_id, owner) -> Path:
        run_id = self._identifier(run_id, "run_id")
        return self._checked_path(self._owner_directory(owner) / run_id)

    def _approval_path(self, run_id, owner, approval_id) -> Path:
        approval_id = self._identifier(approval_id, "approval_id")
        return self._checked_path(
            self._run_directory(run_id, owner) / "approvals" / f"{approval_id}.json"
        )

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any] | None:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, RecursionError):
            raise ApprovalError("store_corrupt", "无法读取审批存储 JSON") from None
        try:
            value = json.loads(text)
        except (json.JSONDecodeError, RecursionError):
            raise ApprovalError("store_corrupt", "审批存储 JSON 损坏") from None
        if not isinstance(value, dict):
            raise ApprovalError("store_corrupt", "审批存储 JSON 必须是对象")
        return value

    def _write_json(self, path: Path, value: dict[str, Any]) -> None:
        path = self._checked_path(path)
        try:
            atomic_write_json(path, value, ensure_ascii=False, allow_nan=False)
        except Exception:
            raise ApprovalError("write_failed") from None

    def _load_run(self, directory: Path, run_id: str, owner: str) -> RunRecord | None:
        if directory.name != run_id:
            raise ApprovalError("store_corrupt", "运行目录身份损坏")
        if directory.parent.name != self._owner_key(owner):
            raise ApprovalError("owner_mismatch")
        value = self._read_json(self._checked_path(directory / "run.json"))
        if value is None:
            return None
        try:
            record = RunRecord.from_dict(value)
        except (TypeError, ValueError, KeyError, RecursionError):
            raise ApprovalError("store_corrupt", "运行记录损坏") from None
        try:
            stored_owner = self._owner(record.owner)
            self._identifier(record.run_id, "run_id")
            stored_key = self._owner_key(stored_owner)
        except ApprovalError:
            raise ApprovalError("store_corrupt", "运行记录身份损坏") from None
        if stored_owner != owner or stored_key != directory.parent.name:
            raise ApprovalError("owner_mismatch")
        if record.run_id != run_id:
            raise ApprovalError("store_corrupt", "运行记录身份不匹配")
        return record

    def _require_run(self, run_id: str, owner: str) -> Path:
        directory = self._run_directory(run_id, owner)
        if self._load_run(directory, run_id, owner) is None:
            raise ApprovalError("run_not_found")
        return directory

    def _run_directories(self, owner: str) -> list[tuple[str, Path]]:
        if not self.root.exists():
            return []
        if not self.root.is_dir():
            raise ApprovalError("path_invalid", "运行数据根目录不是目录")
        owner_directory = self._owner_directory(owner)
        if not owner_directory.exists():
            return []
        if not owner_directory.is_dir():
            raise ApprovalError("store_corrupt", "owner 存储目录无效")
        try:
            entries = sorted(owner_directory.iterdir(), key=lambda path: path.name)
        except OSError:
            raise ApprovalError("store_corrupt", "无法扫描 owner 运行目录") from None
        directories = []
        for entry in entries:
            if not entry.is_dir():
                continue
            run_id = self._identifier(entry.name, "run_id")
            directories.append((run_id, self._checked_path(entry)))
        return directories

    def _runs_for_owner(self, owner: str) -> list[tuple[str, Path, RunRecord]]:
        runs = []
        for run_id, directory in self._run_directories(owner):
            record = self._load_run(directory, run_id, owner)
            if record is not None:
                runs.append((run_id, directory, record))
        return runs

    def _load_approval(
        self, path: Path, run_id: str, approval_id: str, owner: str,
    ) -> Approval | None:
        value = self._read_json(path)
        if value is None:
            return None
        try:
            record = Approval.from_dict(value)
            self._validate_approval(record)
        except (ApprovalError, TypeError, ValueError, KeyError, RecursionError):
            raise ApprovalError("store_corrupt", "审批记录损坏") from None
        if path.name != f"{approval_id}.json" or record.approval_id != approval_id:
            raise ApprovalError("store_corrupt", "审批记录 ID 不匹配")
        if record.run_id != run_id:
            raise ApprovalError("store_corrupt", "审批记录 run_id 不匹配")
        if record.owner != owner:
            raise ApprovalError("owner_mismatch")
        return record

    def _approval_files(self, directory: Path) -> list[Path]:
        directory = self._checked_path(directory)
        if not directory.exists():
            return []
        if not directory.is_dir():
            raise ApprovalError("store_corrupt", "审批目录无效")
        try:
            entries = sorted(directory.iterdir(), key=lambda path: path.name)
        except OSError:
            raise ApprovalError("store_corrupt", "无法扫描审批目录") from None
        return [
            self._checked_path(path) for path in entries
            if path.suffix == ".json" and not path.name.startswith(".")
        ]

    def create(self, approval: Approval) -> Approval:
        """Validate and persist an approval without replacing an existing ID."""
        approval = self._validate_approval(approval)
        if approval.consumed is True:
            raise ApprovalError("invalid_approval", "已消费审批不能创建")
        with self._lock:
            self._require_run(approval.run_id, approval.owner)
            for run_id, _, _ in self._runs_for_owner(approval.owner):
                path = self._approval_path(run_id, approval.owner, approval.approval_id)
                if self._load_approval(path, run_id, approval.approval_id, approval.owner) is not None:
                    raise ApprovalError("approval_exists")
            path = self._approval_path(approval.run_id, approval.owner, approval.approval_id)
            self._write_json(path, approval.to_dict())
        return approval

    def get(self, approval_id: str, owner: str) -> Approval | None:
        """Find one approval by ID, scanning only the requested owner's runs."""
        approval_id = self._identifier(approval_id, "approval_id")
        owner = self._owner(owner)
        with self._lock:
            matches = []
            for run_id, _, _ in self._runs_for_owner(owner):
                path = self._approval_path(run_id, owner, approval_id)
                record = self._load_approval(path, run_id, approval_id, owner)
                if record is not None:
                    matches.append(record)
            if len(matches) > 1:
                raise ApprovalError("store_corrupt", "owner 审批 ID 不唯一")
            return matches[0] if matches else None

    def list_for_run(self, run_id: str, owner: str) -> list[Approval]:
        """List one owner's approvals for a run in stable creation order."""
        run_id = self._identifier(run_id, "run_id")
        owner = self._owner(owner)
        with self._lock:
            directory = self._run_directory(run_id, owner)
            if self._load_run(directory, run_id, owner) is None:
                return []
            records = []
            for path in self._approval_files(directory / "approvals"):
                approval_id = self._identifier(path.stem, "approval_id")
                record = self._load_approval(path, run_id, approval_id, owner)
                if record is not None:
                    records.append(record)
            return sorted(records, key=lambda record: (record.created_at, record.approval_id))

    def consume(self, approval: Approval) -> bool:
        """Atomically consume an exact, granted, unexpired disk record once.

        No failure path removes or replays a record, and the supplied frozen
        dataclass is never modified. All validation and I/O failures deny use.
        """
        try:
            approval = self._validate_approval(approval)
            with self._lock:
                directory = self._run_directory(approval.run_id, approval.owner)
                if self._load_run(directory, approval.run_id, approval.owner) is None:
                    return False
                path = self._approval_path(approval.run_id, approval.owner, approval.approval_id)
                current = self._load_approval(path, approval.run_id, approval.approval_id, approval.owner)
                if current is None or current != approval:
                    return False
                if current.granted is not True or current.consumed is not False:
                    return False
                now = time.time()
                if not current.expires_at > now:
                    return False
                updated = replace(current, consumed=True, consumed_at=now)
                self._validate_approval(updated)
                self._write_json(path, updated.to_dict())
                return True
        except Exception:
            return False


__all__ = ["ApprovalError", "ApprovalStore"]
