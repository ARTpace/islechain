"""应用自有数据的保留计划、只读预览与显式确认清理。"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from core.user_paths import user_data_dir

DAY = 24 * 60 * 60
MAX_SCAN_ENTRIES = 250_000
MAX_CANDIDATES = 10_000
MAX_REFERENCE_FILE_BYTES = 64 * 1024**2
CONFIRMATION = "CLEAN"
NEVER_DELETE = (
    "accounts", "assets", "output", "input", "history.json", "conversations", "canvases",
    "canvas-projects.json", "projects", "game-projects", "generation-data.sqlite3",
    "generation-data.sqlite3-wal", "generation-data.sqlite3-shm", "ability-library",
    "workflows", "thumbnails", "backups", "temp", "cache", "logs/migrations",
    "logs/lifecycle", "logs/image-model-deployment", "logs/cli/cli_state.json",
    "logs/cli/cli_status_cache.json", "mcp-logs", "unity-cli-logs", "uloop-cli-logs",
    "node-plugins", "rodin3d", "api.env", "users.json", "api_providers.json",
    "global_config.json", "agent-runs", "agent-usage", "agent-delegations",
)


class LifecycleError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    id: str
    label: str
    root: str
    max_age_seconds: int
    max_bytes: int | None = None
    max_files: int | None = None


POLICIES = (
    Policy("logs", "普通运行日志", "logs", 14 * DAY, 200 * 1024**2, 20),
    Policy("previews", "派生媒体预览", "previews", 7 * DAY, 2 * 1024**3),
)
_POLICY_BY_ID = {policy.id: policy for policy in POLICIES}
_LOCK = threading.Lock()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def _absolute(path: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _root_for(policy: Policy, home: Path) -> Path:
    if policy.root == "logs":
        return home / "logs"
    if policy.root == "previews":
        return home / "media_previews"
    raise LifecycleError("未知清理根路径")


def _validate_root(root: Path, home: Path) -> None:
    if not root.is_absolute() or root == Path(root.anchor) or root == home or not _inside(root, home):
        raise LifecycleError("清理根路径无效")
    if _is_link(root):
        raise LifecycleError("清理根路径不能是符号链接或目录联接")
    try:
        resolved = root.resolve()
    except (OSError, RuntimeError) as exc:
        raise LifecycleError("无法解析清理根路径") from exc
    if os.path.normcase(str(resolved)) != os.path.normcase(str(root)):
        raise LifecycleError("清理根路径包含链接或未规范化组件")
    if resolved == home or not _inside(resolved, home):
        raise LifecycleError("清理根路径越出用户数据目录")


def _iter_files(policy: Policy, root: Path, home: Path, warnings: list[str]):
    _validate_root(root, home)
    if not root.exists():
        return
    if not root.is_dir():
        raise LifecycleError("清理根路径不是目录")

    directories = [root]
    if policy.root == "logs":
        directories = [root]
        for name in ("cli", "comfyui"):
            child = root / name
            if child.exists():
                if _is_link(child) or not child.is_dir():
                    raise LifecycleError("日志子目录包含链接或类型无效")
                directories.append(child)

    scanned = 0
    pending = list(reversed(directories))
    while pending:
        current = pending.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                scanned += 1
                if scanned > MAX_SCAN_ENTRIES:
                    raise LifecycleError("待扫描文件过多，请分批处理")
                path = Path(entry.path)
                state = path.lstat()
                if _is_link(path):
                    warnings.append(f"跳过链接：{path}")
                    continue
                if stat.S_ISDIR(state.st_mode):
                    if policy.root != "logs":
                        pending.append(path)
                    continue
                if not stat.S_ISREG(state.st_mode):
                    warnings.append(f"跳过特殊文件：{path}")
                    continue
                if policy.root == "logs":
                    if current == root:
                        if not entry.name.endswith(".log"):
                            continue
                    elif current.name == "cli":
                        if not (entry.name.startswith("cli-") and entry.name.endswith(".log")):
                            continue
                    elif current.name == "comfyui":
                        if not (entry.name.startswith("comfyui-") and entry.name.endswith(".log")):
                            continue
                    else:
                        continue
                elif path.suffix.lower() not in {".png", ".webp"}:
                    continue
                yield path, state


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _reference_files(home: Path):
    direct = [home / "history.json"]
    for name in ("canvases", "conversations", "projects", "game-projects"):
        directory = home / name
        if not directory.exists():
            continue
        if _is_link(directory) or not directory.is_dir():
            raise LifecycleError("媒体引用目录包含链接或类型无效")
        for current, dirs, files in os.walk(directory, followlinks=False):
            parent = Path(current)
            kept = []
            for dirname in sorted(dirs):
                path = parent / dirname
                if _is_link(path):
                    raise LifecycleError("媒体引用目录包含链接，预览清理已禁用")
                kept.append(dirname)
            dirs[:] = kept
            for filename in sorted(files):
                if filename.endswith(".json"):
                    direct.append(parent / filename)
    scanned = 0
    for path in direct:
        if not path.exists():
            continue
        scanned += 1
        if scanned > MAX_SCAN_ENTRIES:
            raise LifecycleError("媒体引用文件过多，预览清理已禁用")
        if _is_link(path) or not path.is_file() or path.stat().st_size > MAX_REFERENCE_FILE_BYTES:
            raise LifecycleError("媒体引用文件无效或过大，预览清理已禁用")
        yield path


def _media_references(home: Path) -> set[str]:
    references: set[str] = set()
    for path in _reference_files(home):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        for value in _strings(data):
            normalized = unquote(value).replace("\\", "/")
            parsed = urlsplit(normalized)
            normalized = parsed.path if parsed.scheme or parsed.netloc else normalized.split("?", 1)[0].split("#", 1)[0]
            references.add(normalized)
            if "/" in normalized:
                name = normalized.rsplit("/", 1)[-1]
                if Path(name).suffix:
                    references.add(name)
    return references


def _is_referenced(path: Path, home: Path, references: set[str]) -> bool:
    relative = path.relative_to(home).as_posix()
    return path.name in references or relative in references or f"media_previews/{path.name}" in references


def _normalize_categories(categories: list[str] | tuple[str, ...] | None) -> list[Policy]:
    if categories is None:
        return list(POLICIES)
    if not isinstance(categories, (list, tuple)):
        raise LifecycleError("清理类别格式无效")
    selected = []
    for value in categories:
        if not isinstance(value, str) or value not in _POLICY_BY_ID:
            raise LifecycleError("包含未知清理类别")
        if value not in {policy.id for policy in selected}:
            selected.append(_POLICY_BY_ID[value])
    return [policy for policy in POLICIES if policy in selected]


def _normalize_protected(paths) -> set[Path]:
    if paths is None:
        return set()
    try:
        if callable(paths):
            paths = paths()
        return {_absolute(path) for path in paths if path}
    except Exception as exc:
        raise LifecycleError("无法确认活动任务状态，已拒绝清理") from exc


def _is_protected(path: Path, protected: set[Path]) -> bool:
    return any(path == item or _inside(path, item) for item in protected)


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def _select_files(policy: Policy, files: list[dict], protected: set[Path], references: set[str], home: Path):
    eligible = []
    protected_count = 0
    now = time.time()
    for path, state in files:
        if _is_protected(path, protected):
            protected_count += 1
            continue
        if policy.id == "previews" and _is_referenced(path, home, references):
            protected_count += 1
            continue
        eligible.append({
            "category": policy.id,
            "path": str(path),
            "relativePath": path.relative_to(home).as_posix() if _inside(path, home) else path.name,
            "bytes": state.st_size,
            "mtimeNs": state.st_mtime_ns,
            "identity": [state.st_dev, state.st_ino],
            "modifiedAt": _iso(state.st_mtime),
        })
    eligible.sort(key=lambda item: (item["mtimeNs"], item["path"]))
    expired = [item for item in eligible if now - item["mtimeNs"] / 1_000_000_000 >= policy.max_age_seconds]
    selected = {id(item): "expired" for item in expired}
    remaining_count = len(eligible) - len(expired)
    remaining_bytes = sum(item["bytes"] for item in eligible) - sum(item["bytes"] for item in expired)
    if policy.max_files is not None or policy.max_bytes is not None:
        for item in eligible:
            over_count = policy.max_files is not None and remaining_count > policy.max_files
            over_bytes = policy.max_bytes is not None and remaining_bytes > policy.max_bytes
            if not over_count and not over_bytes:
                break
            if id(item) in selected:
                continue
            selected[id(item)] = "capacity"
            remaining_count -= 1
            remaining_bytes -= item["bytes"]
    candidates = []
    for item in eligible:
        reason = selected.get(id(item))
        if reason:
            candidates.append({**item, "reason": reason})
    return candidates, protected_count, remaining_count, remaining_bytes


def _build_plan(categories=None, protected_paths=None, home: str | Path | None = None):
    root = Path(home or user_data_dir()).resolve()
    selected_policies = _normalize_categories(categories)
    protected = _normalize_protected(protected_paths)
    warnings: list[str] = []
    candidates: list[dict] = []
    protected_count = 0
    scanned = 0
    references: set[str] = set()
    previews_enabled = True
    if any(policy.id == "previews" for policy in selected_policies):
        try:
            references = _media_references(root)
        except (OSError, ValueError, LifecycleError) as exc:
            previews_enabled = False
            warnings.append(f"媒体引用检查失败，预览清理已禁用：{exc}")

    category_rows = []
    for policy in selected_policies:
        policy_root = _root_for(policy, root)
        files = list(_iter_files(policy, policy_root, root, warnings))
        scanned += len(files)
        enabled = policy.id != "previews" or previews_enabled
        if enabled:
            chosen, skipped, remaining_count, remaining_bytes = _select_files(
                policy, files, protected, references, root,
            )
            candidates.extend(chosen)
            protected_count += skipped
            if ((policy.max_files is not None and remaining_count > policy.max_files)
                    or (policy.max_bytes is not None and remaining_bytes > policy.max_bytes)):
                warnings.append(f"{policy.label}仍有受保护文件，无法在不删除它们的情况下满足容量上限")
        else:
            protected_count += len(files)
        category_rows.append({
            "id": policy.id,
            "label": policy.label,
            "maxAgeDays": policy.max_age_seconds / DAY,
            "maxBytes": policy.max_bytes,
            "maxFiles": policy.max_files,
            "deletionEnabled": enabled,
            "fileCount": len(files),
        })

    candidates.sort(key=lambda item: (item["mtimeNs"], item["category"], item["path"]))
    truncated = max(0, len(candidates) - MAX_CANDIDATES)
    candidates = candidates[:MAX_CANDIDATES]
    if truncated:
        warnings.append(f"候选文件超过单次上限，本次仅计划最早的 {MAX_CANDIDATES} 个")
    fingerprint = hashlib.sha256(json.dumps({
        "version": 2,
        "items": [[item["category"], item["path"], item["identity"], item["bytes"], item["mtimeNs"]]
                  for item in candidates],
    }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    public_candidates = [{key: value for key, value in item.items() if key not in {"identity", "mtimeNs"}}
                         for item in candidates]
    plan = {
        "schemaVersion": 1,
        "planId": fingerprint,
        "dryRun": True,
        "confirmation": CONFIRMATION,
        "categories": category_rows,
        "candidates": public_candidates,
        "counts": {
            "files": len(candidates),
            "bytes": sum(item["bytes"] for item in candidates),
            "protected": protected_count,
            "scanned": scanned,
            "truncated": truncated,
        },
        "warnings": warnings,
        "neverDelete": list(NEVER_DELETE),
    }
    return plan, candidates


def plan_cleanup(categories=None, protected_paths=None, home: str | Path | None = None) -> dict:
    plan, _ = _build_plan(categories, protected_paths, home)
    return plan


def _safe_to_delete(item: dict, policy: Policy, home: Path) -> bool:
    path = _absolute(item["path"])
    root = _root_for(policy, home)
    try:
        _validate_root(root, home)
        relative = path.relative_to(root)
        if not relative.parts or _is_link(path):
            return False
        current = root
        for part in relative.parts[:-1]:
            current = current / part
            if _is_link(current) or not current.is_dir():
                return False
        resolved_root = root.resolve()
        resolved_parent = path.parent.resolve()
        return resolved_parent == resolved_root or _inside(resolved_parent, resolved_root)
    except (OSError, RuntimeError, ValueError):
        return False


def _unchanged(item: dict) -> bool:
    try:
        state = _absolute(item["path"]).lstat()
        return (stat.S_ISREG(state.st_mode)
                and [state.st_dev, state.st_ino] == item["identity"]
                and state.st_size == item["bytes"]
                and state.st_mtime_ns == item["mtimeNs"])
    except OSError:
        return False


def _ensure_directory(home: Path, relative: str) -> Path:
    current = home
    for part in Path(relative).parts:
        current = current / part
        if _is_link(current):
            raise LifecycleError("审计目录包含链接")
        if current.exists() and not current.is_dir():
            raise LifecycleError("审计路径不是目录")
        current.mkdir(exist_ok=True)
        if _is_link(current) or not current.is_dir():
            raise LifecycleError("审计目录创建后校验失败")
    return current


def _write_audit(path: Path, data: dict, replace: bool = False) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if hasattr(os, "chmod"):
            os.chmod(temporary, 0o600)
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def cleanup(categories=None, confirm: str = "", plan_id: str = "", protected_paths=None,
            home: str | Path | None = None) -> dict:
    with _LOCK:
        root = Path(home or user_data_dir()).resolve()
        plan, candidates = _build_plan(categories, protected_paths, root)
        if not confirm:
            return {"executed": False, "plan": plan}
        if confirm != CONFIRMATION:
            raise LifecycleError("清理确认口令无效")
        if not plan_id or plan_id != plan["planId"]:
            raise LifecycleError("清理计划已变化，请重新预览")

        audit_directory = _ensure_directory(root, "logs/lifecycle")
        audit_path = audit_directory / f"cleanup-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}.json"
        _write_audit(audit_path, {
            "status": "started",
            "startedAt": datetime.now(timezone.utc).isoformat(),
            "planId": plan_id,
            "counts": plan["counts"],
        })
        protected = _normalize_protected(protected_paths)
        deleted = []
        skipped = []
        failures = []
        try:
            for item in candidates:
                policy = _POLICY_BY_ID[item["category"]]
                if _is_protected(_absolute(item["path"]), protected):
                    skipped.append({**{key: item[key] for key in ("category", "path", "bytes")}, "reason": "active"})
                    continue
                if not _unchanged(item) or not _safe_to_delete(item, policy, root):
                    skipped.append({**{key: item[key] for key in ("category", "path", "bytes")}, "reason": "changed-or-unsafe"})
                    continue
                try:
                    _absolute(item["path"]).unlink()
                    deleted.append({key: item[key] for key in ("category", "path", "bytes")})
                except OSError as exc:
                    failures.append({"category": item["category"], "path": item["path"], "error": type(exc).__name__})
            result = {
                "executed": True,
                "planId": plan_id,
                "deleted": deleted,
                "skipped": skipped,
                "failures": failures,
                "counts": {
                    "files": len(deleted),
                    "bytes": sum(item["bytes"] for item in deleted),
                    "skipped": len(skipped),
                    "failed": len(failures),
                },
                "auditFile": audit_path.relative_to(root).as_posix(),
            }
        except Exception as exc:
            result = {"executed": True, "planId": plan_id, "error": type(exc).__name__, "auditFile": audit_path.relative_to(root).as_posix()}
            _write_audit(audit_path, {**result, "status": "failed", "finishedAt": datetime.now(timezone.utc).isoformat()}, replace=True)
            raise
        try:
            _write_audit(audit_path, {**result, "status": "finished", "finishedAt": datetime.now(timezone.utc).isoformat()}, replace=True)
        except OSError:
            result["auditWarning"] = "清理已完成，但最终审计记录写入失败；已保留开始记录"
        return result
