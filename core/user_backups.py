"""用户数据备份、校验与安全合并恢复。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from core.user_paths import temp_dir, user_data_dir

SCHEMA_VERSION = 1
ARCHIVE_ROOT = "islechain-data"
MANIFEST_NAME = "manifest.json"
MANIFEST_PATH = f"{ARCHIVE_ROOT}/{MANIFEST_NAME}"
MAX_ARCHIVE_BYTES = 4 * 1024**3
MAX_TOTAL_BYTES = 64 * 1024**3
MAX_FILE_BYTES = 8 * 1024**3
MAX_ENTRIES = 250_000
MAX_MANIFEST_BYTES = 64 * 1024**2
EXCLUDED_ROOTS = {"backups", "cache", "temp"}
EXCLUDED_NAMES = {".DS_Store", "Thumbs.db", "__pycache__"}
SECRET_PATHS = {"api.env", "users.json", "api_providers.json"}
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class BackupError(ValueError):
    pass


class BackupTooLarge(BackupError):
    pass


class UnsafeBackup(BackupError):
    pass


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def _digest_stream(stream, writer=None) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
        total += len(chunk)
        if writer is not None:
            writer.write(chunk)
    return digest.hexdigest(), total


def _safe_relative(name: str) -> str:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise UnsafeBackup("备份包含无效路径")
    path = PurePosixPath(name)
    if path.is_absolute() or path.as_posix() != name or any(part in {"", ".", ".."} for part in path.parts):
        raise UnsafeBackup("备份包含越界路径")
    for part in path.parts:
        if (any(ord(char) < 32 for char in part) or any(char in '<>:"|?*' for char in part)
                or part.endswith((" ", ".")) or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED):
            raise UnsafeBackup("备份包含 Windows 不兼容路径")
    return name


def _archive_relative(name: str) -> str:
    prefix = ARCHIVE_ROOT + "/"
    if not name.startswith(prefix):
        raise UnsafeBackup("备份包含未知包内路径")
    return _safe_relative(name[len(prefix):])


def _backup_dir(home: str | Path) -> Path:
    return Path(home or user_data_dir()).resolve() / "backups"


def backup_path(name: str, home: str | Path | None = None) -> Path:
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".zip"):
        raise BackupError("备份文件名无效")
    root = _backup_dir(home)
    if _is_link(root):
        raise BackupError("备份目录不能是符号链接或联接")
    path = root / name
    if _is_link(path) or path.resolve().parent != root.resolve():
        raise BackupError("备份文件不存在或路径无效")
    if not path.is_file():
        raise FileNotFoundError("备份文件不存在")
    return path


def _validate_manifest(metadata) -> dict:
    if not isinstance(metadata, dict) or metadata.get("schemaVersion") != SCHEMA_VERSION:
        raise UnsafeBackup("未知备份格式")
    if metadata.get("application") != "islechain":
        raise UnsafeBackup("备份应用标识无效")
    if not isinstance(metadata.get("createdAt", ""), str):
        raise UnsafeBackup("备份创建时间无效")
    for key in ("excluded", "changedDuringBackup"):
        values = metadata.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise UnsafeBackup("备份清单包含无效附加信息")
    entries = metadata.get("entries")
    if not isinstance(entries, dict) or len(entries) > MAX_ENTRIES:
        raise UnsafeBackup("备份清单无效或条目过多")
    total = 0
    normalized = {}
    for name, item in entries.items():
        relative = _safe_relative(name)
        if relative in normalized or not isinstance(item, dict):
            raise UnsafeBackup("备份清单包含重复或无效条目")
        size = item.get("bytes")
        checksum = item.get("sha256")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_FILE_BYTES:
            raise UnsafeBackup("备份单文件大小无效")
        if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise UnsafeBackup("备份校验值无效")
        total += size
        normalized[relative] = {"bytes": size, "sha256": checksum}
    if total > MAX_TOTAL_BYTES:
        raise BackupTooLarge("备份解压容量超过限制")
    return {**metadata, "entries": normalized, "totalBytes": total}


def _read_archive(archive: zipfile.ZipFile, verify_content: bool = False) -> tuple[dict, dict[str, zipfile.ZipInfo]]:
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES + 1:
        raise UnsafeBackup("备份条目过多")
    names = [info.filename for info in infos]
    if len({name.casefold() for name in names}) != len(names):
        raise UnsafeBackup("备份路径重复或大小写冲突")
    try:
        manifest_info = archive.getinfo(MANIFEST_PATH)
    except KeyError as exc:
        raise UnsafeBackup("备份缺少清单") from exc
    if manifest_info.is_dir() or manifest_info.file_size > MAX_MANIFEST_BYTES:
        raise UnsafeBackup("备份清单无效或过大")
    try:
        metadata = _validate_manifest(json.loads(archive.read(manifest_info)))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise UnsafeBackup("备份清单无法解析") from exc
    files: dict[str, zipfile.ZipInfo] = {}
    declared_total = 0
    for info in infos:
        if info.is_dir() and info.filename.rstrip("/") == ARCHIVE_ROOT:
            continue
        relative = _archive_relative(info.filename.removesuffix("/")) if info.is_dir() else _archive_relative(info.filename)
        mode = info.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if info.flag_bits & 1 or file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
            raise UnsafeBackup("备份不支持加密、链接或特殊文件")
        if info.is_dir():
            continue
        relative = _archive_relative(info.filename)
        if relative == MANIFEST_NAME:
            continue
        expected = metadata["entries"].get(relative)
        if expected is None or info.file_size != expected["bytes"]:
            raise UnsafeBackup("备份文件与清单不匹配")
        files[relative] = info
        declared_total += info.file_size
    if set(files) != set(metadata["entries"]) or declared_total != metadata["totalBytes"]:
        raise UnsafeBackup("备份清单与文件集合不匹配")
    if verify_content:
        for relative, info in files.items():
            with archive.open(info) as source:
                checksum, size = _digest_stream(source)
            expected = metadata["entries"][relative]
            if size != expected["bytes"] or checksum != expected["sha256"]:
                raise UnsafeBackup(f"备份校验失败：{relative}")
    return metadata, files


def _summary(name: str, path: Path, metadata: dict) -> dict:
    return {
        "name": name,
        "size": path.stat().st_size,
        "createdAt": metadata.get("createdAt") or "",
        "fileCount": len(metadata["entries"]),
        "totalBytes": metadata["totalBytes"],
        "containsSecrets": any(name in SECRET_PATHS for name in metadata["entries"]),
        "downloadUrl": f"/api/user-data/backups/{name}/download",
    }


def list_backups(home: str | Path | None = None) -> list[dict]:
    root = _backup_dir(home)
    if _is_link(root):
        raise BackupError("备份目录不能是符号链接或联接")
    if not root.is_dir():
        return []
    result = []
    for path in root.iterdir():
        if _is_link(path) or not path.is_file() or path.suffix != ".zip":
            continue
        try:
            if path.stat().st_size > MAX_ARCHIVE_BYTES:
                raise BackupTooLarge("备份文件超过限制")
            with zipfile.ZipFile(path) as archive:
                metadata, _ = _read_archive(archive)
            result.append({**_summary(path.name, path, metadata), "valid": True, "contentVerified": False})
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            result.append({"name": path.name, "size": path.stat().st_size, "valid": False,
                           "error": str(exc)[:200]})
    result.sort(key=lambda item: (item.get("createdAt") or "", item["name"]), reverse=True)
    return result


def inspect_backup(name: str, home: str | Path | None = None) -> dict:
    path = backup_path(name, home)
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise BackupTooLarge("备份文件超过限制")
    with zipfile.ZipFile(path) as archive:
        metadata, _ = _read_archive(archive, verify_content=True)
    return {**_summary(name, path, metadata), "valid": True, "contentVerified": True,
            "excluded": metadata.get("excluded") or [],
            "changedDuringBackup": metadata.get("changedDuringBackup") or []}


def create_backup(home: str | Path | None = None) -> dict:
    root = Path(home or user_data_dir()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    backup_root = _backup_dir(root)
    if _is_link(backup_root):
        raise BackupError("备份目录不能是符号链接或联接")
    backup_root.mkdir(parents=True, exist_ok=True)
    if _is_link(backup_root) or backup_root.resolve().parent != root:
        raise BackupError("备份目录路径无效")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"islechain-{stamp}-{uuid4().hex[:8]}.zip"
    temporary = backup_root / f".{name}.{uuid4().hex}.tmp"
    destination = backup_root / name
    entries: dict[str, dict] = {}
    excluded: list[str] = []
    changed: list[str] = []
    total = 0
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for current, dirs, files in os.walk(root, followlinks=False):
                parent = Path(current)
                relative_parent = parent.relative_to(root)
                kept_dirs = []
                for dirname in sorted(dirs):
                    relative = (relative_parent / dirname).as_posix()
                    path = parent / dirname
                    if ((not relative_parent.parts and dirname in EXCLUDED_ROOTS)
                            or dirname in EXCLUDED_NAMES
                            or (relative_parent.parts == ("logs",) and dirname != "migrations")
                            or _is_link(path)):
                        excluded.append(relative)
                    else:
                        kept_dirs.append(dirname)
                dirs[:] = kept_dirs
                for filename in sorted(files):
                    relative = (relative_parent / filename).as_posix()
                    path = parent / filename
                    if (filename in EXCLUDED_NAMES or filename.endswith((".pyc", ".pyo"))
                            or (relative_parent.parts == ("logs",))
                            or _is_link(path)):
                        excluded.append(relative)
                        continue
                    try:
                        _safe_relative(relative)
                    except UnsafeBackup:
                        excluded.append(relative)
                        continue
                    if not path.is_file():
                        excluded.append(relative)
                        continue
                    before = path.stat()
                    if before.st_size > MAX_FILE_BYTES:
                        raise BackupTooLarge(f"单文件超过限制：{relative}")
                    total -= before.st_size
                    if len(entries) >= MAX_ENTRIES:
                        raise BackupTooLarge("备份条目数超过限制")
                    info = zipfile.ZipInfo(f"{ARCHIVE_ROOT}/{relative}", datetime.now().timetuple()[:6])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = (stat.S_IFREG | 0o600) << 16
                    with path.open("rb") as source, archive.open(info, "w") as target:
                        checksum, size = _digest_stream(source, target)
                    after = path.stat()
                    total += size
                    if total > MAX_TOTAL_BYTES:
                        raise BackupTooLarge("备份总容量超过限制")
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != before.st_size:
                        changed.append(relative)
                    entries[relative] = {"bytes": size, "sha256": checksum}
            metadata = {
                "application": "islechain",
                "schemaVersion": SCHEMA_VERSION,
                "createdAt": datetime.now(timezone.utc).isoformat(),
                "entries": entries,
                "excluded": excluded,
                "changedDuringBackup": changed,
            }
            archive.writestr(MANIFEST_PATH, json.dumps(metadata, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        if temporary.stat().st_size > MAX_ARCHIVE_BYTES:
            raise BackupTooLarge("备份文件超过限制")
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        if hasattr(os, "chmod"):
            os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return inspect_backup(name, root)


def _install_file(source: Path, destination: Path, root: Path) -> tuple[Path, tuple[int, int], str] | None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.restore-", dir=destination.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as writer, source.open("rb") as reader:
            checksum, size = _digest_stream(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        if size != source.stat().st_size:
            raise OSError("恢复暂存文件大小不匹配")
        with temporary.open("rb") as stream:
            if _digest_stream(stream)[0] != checksum:
                raise OSError("恢复暂存文件校验失败")
        temporary.resolve().relative_to(root)
        destination.parent.resolve().relative_to(root)
        state = temporary.lstat()
        if not stat.S_ISREG(state.st_mode):
            raise OSError("恢复暂存文件类型无效")
        try:
            os.link(temporary, destination)
        except FileExistsError:
            return None
        return destination, (state.st_dev, state.st_ino), checksum
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _destination_kind(home: Path, relative: str) -> str:
    destination = home / relative
    current = home
    for part in PurePosixPath(relative).parts[:-1]:
        current = current / part
        if _is_link(current):
            return "unsafe-parent"
        if current.exists() and not current.is_dir():
            return "blocked-parent"
    if _is_link(destination):
        return "symlink"
    if destination.is_file():
        return "file"
    if destination.is_dir():
        return "directory"
    return "missing"


def _same_file(left: Path, right: Path) -> bool:
    if left.stat().st_size != right.stat().st_size:
        return False
    with left.open("rb") as first, right.open("rb") as second:
        while True:
            a = first.read(1024 * 1024)
            b = second.read(1024 * 1024)
            if a != b:
                return False
            if not a:
                return True


def _same_archive_file(archive: zipfile.ZipFile, info: zipfile.ZipInfo, path: Path) -> bool:
    if path.stat().st_size != info.file_size:
        return False
    with path.open("rb") as current, archive.open(info) as stored:
        while True:
            left = current.read(1024 * 1024)
            right = stored.read(1024 * 1024)
            if left != right:
                return False
            if not left:
                return True


def plan_restore(name: str, home: str | Path | None = None) -> dict:
    root = Path(home or user_data_dir()).resolve()
    path = backup_path(name, root)
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise BackupTooLarge("备份文件超过限制")
    counts = {"new": 0, "same": 0, "conflict": 0}
    samples = {"new": [], "same": [], "conflict": []}
    with zipfile.ZipFile(path) as archive:
        metadata, files = _read_archive(archive, verify_content=True)
        for relative, info in files.items():
            kind = _destination_kind(root, relative)
            if kind == "file":
                kind = "same" if _same_archive_file(archive, info, root / relative) else "conflict"
            elif kind == "missing":
                kind = "new"
            else:
                kind = "conflict"
            counts[kind] += 1
            if len(samples[kind]) < 200:
                samples[kind].append(relative)
    return {"backup": name, "mode": "merge", "counts": counts, "samples": samples,
            "containsSecrets": _summary(name, path, metadata)["containsSecrets"]}


def _ensure_parents(root: Path, relative: str, created_dirs: list[Path]) -> bool:
    current = root
    for part in PurePosixPath(relative).parts[:-1]:
        current = current / part
        if _is_link(current):
            return False
        if current.exists():
            if not current.is_dir():
                return False
            continue
        try:
            current.mkdir()
            created_dirs.append(current)
        except FileExistsError:
            if _is_link(current) or not current.is_dir():
                return False
    return True


def _rollback(files: list[tuple[Path, tuple[int, int], str]], dirs: list[Path]) -> None:
    for path, identity, checksum in reversed(files):
        try:
            current = path.lstat()
            if (current.st_dev, current.st_ino) != identity or not stat.S_ISREG(current.st_mode):
                continue
            with path.open("rb") as stream:
                if _digest_stream(stream)[0] != checksum:
                    continue
            path.unlink(missing_ok=True)
        except OSError:
            continue
    for path in reversed(dirs):
        try:
            path.rmdir()
        except OSError:
            pass


def restore_backup(name: str, home: str | Path | None = None) -> dict:
    root = Path(home or user_data_dir()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = backup_path(name, root)
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise BackupTooLarge("备份文件超过限制")
    staging_parent = Path(temp_dir())
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="restore-", dir=staging_parent))
    created_files: list[tuple[Path, tuple[int, int], str]] = []
    created_dirs: list[Path] = []
    counts = {"restored": 0, "unchanged": 0, "conflict": 0}
    conflicts: list[dict] = []
    try:
        with zipfile.ZipFile(path) as archive:
            metadata, files = _read_archive(archive)
            for relative, info in files.items():
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                checksum = hashlib.sha256()
                size = 0
                with archive.open(info) as source, target.open("xb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            raise UnsafeBackup("备份单文件超过限制")
                        checksum.update(chunk)
                        output.write(chunk)
                expected = metadata["entries"][relative]
                if size != expected["bytes"] or checksum.hexdigest() != expected["sha256"]:
                    raise UnsafeBackup(f"备份校验失败：{relative}")
            for relative in sorted(files, key=lambda value: (value.count("/"), value)):
                source = staging / relative
                destination = root / relative
                if not _ensure_parents(root, relative, created_dirs):
                    counts["conflict"] += 1
                    if len(conflicts) < 200:
                        conflicts.append({"path": relative, "reason": "目标父目录被占用或为链接"})
                    continue
                if _is_link(destination) or destination.is_dir():
                    counts["conflict"] += 1
                    if len(conflicts) < 200:
                        conflicts.append({"path": relative, "reason": "目标已存在且类型不同"})
                    continue
                try:
                    destination.resolve().relative_to(root)
                    destination.parent.resolve().relative_to(root)
                except ValueError:
                    counts["conflict"] += 1
                    if len(conflicts) < 200:
                        conflicts.append({"path": relative, "reason": "目标路径解析后越界"})
                    continue
                if destination.exists():
                    if destination.is_file() and _same_file(destination, source):
                        counts["unchanged"] += 1
                    else:
                        counts["conflict"] += 1
                        if len(conflicts) < 200:
                            conflicts.append({"path": relative, "reason": "目标已存在且内容不同"})
                    continue
                installed = _install_file(source, destination, root)
                if installed is None:
                    counts["conflict"] += 1
                    if len(conflicts) < 200:
                        conflicts.append({"path": relative, "reason": "目标在恢复期间被创建"})
                    continue
                created_files.append(installed)
                counts["restored"] += 1
        return {"backup": name, "mode": "merge", **counts, "conflicts": conflicts,
                "containsSecrets": _summary(name, path, metadata)["containsSecrets"]}
    except Exception:
        _rollback(created_files, created_dirs)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
