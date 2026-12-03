"""个人数据、缓存与临时目录的统一布局。

内置源码和工作流保持只读；生成图、历史、账号、会话、密钥与用户配置
放到当前系统用户目录，可用环境变量 ISLECHAIN_HOME 改位置（旧名
ART_CANVAS_HOME 仍兼容）。

应用目录名由 APP_ID 决定；历史名字写在 LEGACY_IDS 里，启动时自动把旧目录
改名到新名字（同盘 rename，不复制、不删数据；失败则继续用旧目录）。

可重建缓存进入系统缓存目录，临时文件进入系统临时目录。

2026-11-29：角色是全局共用的，角色域数据不再按账号分目录，
统一收进 <用户数据根>/ability-library/ 下（见 ABILITY_LAYOUT）。
"""
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

APP_ID = "islechain"

# 历史应用名：从旧到新排。以后再改名，只往这里加一个字符串，
# 下面的路径逻辑一行都不用动。
LEGACY_IDS = ("art-canvas",)

# 改名失败过的旧目录（被进程占用 / 权限不足）：本进程内不再重试，避免刷日志。
_ADOPT_FAILED: set[str] = set()


def _platform_data_base() -> str:
    """各平台「应用数据根」的父目录。"""
    if os.name == "nt":
        return os.environ.get("APPDATA") or os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def _data_home(base: str) -> str:
    """定位数据目录，必要时把旧名字迁到新名字。

    1. 新目录已存在 → 直接用
    2. 否则从旧到新找第一个存在的旧目录，rename 成新名字（同盘瞬间完成，不复制）
    3. rename 失败（被占用 / 权限 / 旧目录是链接）→ 继续用旧目录，不崩、不丢数据
    """
    current = os.path.join(base, APP_ID)
    if os.path.exists(current):
        return current
    for legacy in LEGACY_IDS:
        old = os.path.join(base, legacy)
        if not os.path.isdir(old):
            continue
        if os.path.islink(old) or bool(getattr(Path(old), "is_junction", lambda: False)()):
            return old  # 是链接就不动它，继续用旧路径
        if old in _ADOPT_FAILED:
            return old
        try:
            os.rename(old, current)
        except OSError as error:
            if os.path.exists(current):
                return current  # 另一个进程刚改完
            _ADOPT_FAILED.add(old)
            print(f"[{APP_ID}] 数据目录改名失败，继续使用旧目录 {old}：{error}", flush=True)
            return old
        print(f"[{APP_ID}] 数据目录已改名：{old} -> {current}", flush=True)
        return current
    return current

# (工程内相对路径, 用户目录内相对路径, 是否目录)
_MOVES = (
    ("output", "output", True),
    ("input", "input", True),
    ("history.json", "history.json", False),
    ("global_config.json", "global_config.json", False),
    ("API/.env", "api.env", False),
    ("data/users.json", "users.json", False),
    ("data/conversations", "conversations", True),
    ("data/canvases", "canvases", True),
    ("data/asset_library.json", "asset_library.json", False),
    ("data/user-prompt-dict.json", "user-prompt-dict.json", False),
    ("data/translate-config.json", "translate-config.json", False),
    ("data/smart-prompt-config.json", "smart-prompt-config.json", False),
    ("data/smart-prompt-presets", "smart-prompt-presets", True),
    ("data/tts_voices", "tts_voices", True),
    ("data/media_previews", "media_previews", True),
    ("data/thumbnails", "thumbnails", True),
    ("data/backups", "backups", True),
    ("data/shared_folders.json", "shared_folders.json", False),
    ("data/runninghub_workflows.json", "runninghub_workflows.json", False),
    ("data/_test_localstorage.json", "_test_localstorage.json", False),
)


def user_data_dir() -> str:
    override = (os.environ.get("ISLECHAIN_HOME") or os.environ.get("ART_CANVAS_HOME") or "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return _data_home(_platform_data_base())


def agent_runs_dir() -> str:
    return os.path.join(user_data_dir(), "agent-runs")


def user_cache_dir() -> str:
    """显式数据根同时隔离缓存；默认跟随系统缓存目录。

    缓存是可重建的，不参与旧目录迁移，直接使用当前应用名。
    """
    if (os.environ.get("ISLECHAIN_HOME") or os.environ.get("ART_CANVAS_HOME") or "").strip():
        return os.path.join(user_data_dir(), "cache")
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_ID, "cache")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Caches", APP_ID)
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, APP_ID)


def temp_dir(subdir: str | None = None) -> str:
    root = os.path.join(tempfile.gettempdir(), "islechain")
    return os.path.join(root, subdir) if subdir else root


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rollback_legacy_file(path: Path, identity: tuple[int, int], checksum: str) -> None:
    try:
        current = path.lstat()
        if (current.st_dev, current.st_ino) != identity or not stat.S_ISREG(current.st_mode):
            return
        if _sha256(path) == checksum:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _install_legacy_file(src: Path, dst: Path, source_hash: str) -> tuple[int, int] | None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{dst.name}.migrate-", dir=dst.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as writer, src.open("rb") as reader:
            shutil.copyfileobj(reader, writer, length=1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
        if _sha256(temporary) != source_hash:
            raise OSError("迁移暂存文件 SHA-256 校验失败")
        state = temporary.lstat()
        if not stat.S_ISREG(state.st_mode):
            raise OSError("迁移暂存文件类型无效")
        try:
            os.link(temporary, dst)
        except FileExistsError:
            return None
        return state.st_dev, state.st_ino
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _copy_legacy_file(src: Path, dst: Path) -> dict:
    record = {"source": str(src), "destination": str(dst), "type": "file"}
    if _same_path(str(src), str(dst)):
        return {**record, "status": "same_path"}
    if not src.exists():
        return {**record, "status": "missing"}
    if _is_link(src) or not src.is_file():
        return {**record, "status": "conflict", "reason": "源不是普通文件"}
    if _is_link(dst):
        return {**record, "status": "conflict", "reason": "目标是链接"}
    if dst.exists():
        same = dst.is_file() and _sha256(src) == _sha256(dst)
        return {**record, "status": "exists" if same else "conflict",
                "reason": None if same else "目标已存在且内容不同"}
    source_hash = _sha256(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    installed = _install_legacy_file(src, dst, source_hash)
    if installed is None:
        same = dst.is_file() and _sha256(src) == _sha256(dst)
        return {**record, "status": "exists" if same else "conflict",
                "reason": None if same else "目标已存在且内容不同"}
    try:
        shutil.copystat(src, dst)
    except Exception:
        _rollback_legacy_file(dst, installed, source_hash)
        raise
    return {**record, "status": "copied", "sha256": source_hash, "bytes": src.stat().st_size}


def _copy_legacy_tree(src: Path, dst: Path) -> tuple[str, list[dict]]:
    if _same_path(str(src), str(dst)):
        return "same_path", []
    if not src.exists():
        return "missing", []
    if _is_link(src) or not src.is_dir():
        return "conflict", []
    if _is_link(dst) or (dst.exists() and not dst.is_dir()):
        return "conflict", []
    if Path(dst.resolve()).is_relative_to(Path(src.resolve())):
        raise ValueError(f"迁移目标不能位于源目录内：{src} -> {dst}")
    dst.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    for item in sorted(src.iterdir(), key=lambda p: p.name):
        target = dst / item.name
        if _is_link(item):
            records.append({"source": str(item), "destination": str(target),
                            "type": "symlink", "status": "skipped"})
        elif item.is_dir():
            status, children = _copy_legacy_tree(item, target)
            records.append({"source": str(item), "destination": str(target),
                            "type": "directory", "status": status})
            records.extend(children)
        else:
            records.append(_copy_legacy_file(item, target))
    return ("copied" if any(r["status"] == "copied" for r in records) else "exists"), records


def _legacy_source_signature(src: Path) -> dict:
    if not src.exists():
        return {"type": "missing"}
    if src.is_file():
        stat = src.stat()
        return {"type": "file", "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    entries = []
    for current, dirs, files in os.walk(src, followlinks=False):
        dirs.sort()
        files.sort()
        for name in dirs + files:
            item = Path(current) / name
            stat = item.lstat()
            kind = "symlink" if _is_link(item) else ("directory" if item.is_dir() else "file")
            entries.append([item.relative_to(src).as_posix(), kind, stat.st_size, stat.st_mtime_ns])
    return {"type": "directory", "entries": entries}


def _legacy_fingerprint(pairs) -> str:
    payload = [
        {"source": str(src), "destination": str(dst), "source_state": _legacy_source_signature(src)}
        for src, dst in pairs
    ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _path_kind(path: Path) -> str:
    if _is_link(path):
        return "symlink"
    if path.is_file():
        return "file"
    if path.is_dir():
        return "directory"
    return "missing" if not path.exists() else "other"


def _path_state(path: Path) -> dict:
    kind = _path_kind(path)
    if kind in {"missing", "other"}:
        return {"type": kind}
    stat = path.lstat()
    return {"type": kind, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _destination_check(record: dict) -> dict | None:
    status = record.get("status")
    if status in {"copied", "exists"}:
        expected = {"kind": "type", "value": record["type"]}
    elif status == "conflict":
        expected = {"kind": "state", "value": _path_state(Path(record["destination"]))}
    else:
        return None
    return {
        "source": record["source"],
        "destination": record["destination"],
        "expected": expected,
    }


def _destination_checks_valid(checks) -> bool:
    if not isinstance(checks, list):
        return False
    for check in checks:
        try:
            path = Path(check["destination"])
            expected = check["expected"]
            actual = _path_kind(path) if expected["kind"] == "type" else _path_state(path)
            if actual != expected["value"]:
                return False
        except (KeyError, OSError, TypeError, ValueError):
            return False
    return True


def migrate_legacy_paths(module: str, pairs, project_dir=None, home=None) -> list[str]:
    """复制旧数据到用户目录，校验哈希、不覆盖、不删源，并写迁移清单。"""
    home_path = Path(home or user_data_dir()).resolve()
    module_name = re.sub(r"[^A-Za-z0-9_-]+", "_", module).strip("_") or "legacy"
    resolved_pairs = []
    for source, destination in pairs:
        src = Path(source)
        dst = Path(destination)
        if project_dir is not None and not src.is_absolute():
            src = Path(project_dir) / src
        if not dst.is_absolute():
            dst = home_path / dst
        resolved_pairs.append((src, dst))
    manifest_dir = home_path / "logs" / "migrations"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    state_path = manifest_dir / f"{module_name}.state.json"
    fingerprint = _legacy_fingerprint(resolved_pairs)
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (state.get("source_fingerprint") == fingerprint
                    and _destination_checks_valid(state.get("destination_checks"))):
                return []
        except (OSError, ValueError):
            pass
    records: list[dict] = []
    copied: list[str] = []
    for src, dst in resolved_pairs:
        if src.is_dir():
            status, children = _copy_legacy_tree(src, dst)
            records.append({"source": str(src), "destination": str(dst),
                            "type": "directory", "status": status})
            records.extend(children)
        else:
            record = _copy_legacy_file(src, dst)
            records.append(record)
            status = record["status"]
        if status == "copied":
            try:
                label = dst.resolve().relative_to(home_path).as_posix()
            except ValueError:
                label = str(dst)
            copied.append(label)
            print(f"[{APP_ID}] 已复制旧数据 {src} -> {dst}", flush=True)
    manifest = {
        "module": module,
        "migrated_at": datetime.now(timezone.utc).isoformat(),
        "copied": copied,
        "pairs": [{"source": str(src), "destination": str(dst)} for src, dst in resolved_pairs],
        "entries": records,
    }
    (manifest_dir / f"{module_name}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    destination_checks = [
        check for record in records
        if (check := _destination_check(record)) is not None
    ]
    state_path.write_text(
        json.dumps({
            "module": module,
            "source_fingerprint": fingerprint,
            "pairs": manifest["pairs"],
            "destination_checks": destination_checks,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return copied


def _migration_name(module: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(module or "")).strip("_") or "legacy"
    return name


def _migration_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _migration_source_allowed(source: Path, home_path: Path) -> bool:
    if not source.is_absolute() or _is_link(source):
        return False
    try:
        resolved = source.resolve()
        roots = (Path(__file__).resolve().parents[1], home_path)
    except (OSError, RuntimeError):
        return False
    return any(resolved == root or _inside(resolved, root) for root in roots)


def migration_conflicts(module: str | None = None, home: str | None = None) -> dict:
    home_path = Path(home or user_data_dir()).resolve()
    directory = home_path / "logs" / "migrations"
    names = [_migration_name(module)] if module else [
        path.name.removesuffix(".json") for path in directory.glob("*.json")
        if not path.name.endswith(".state.json")
    ]
    rows = []
    for name in sorted(set(names)):
        manifest = _migration_json(directory / f"{name}.json")
        conflicts = []
        for entry in manifest.get("entries") or []:
            if not isinstance(entry, dict) or entry.get("status") != "conflict":
                continue
            source = Path(str(entry.get("source") or ""))
            destination = Path(str(entry.get("destination") or ""))
            conflicts.append({
                "source": str(source),
                "destination": str(destination),
                "type": entry.get("type") or "",
                "reason": entry.get("reason") or "目标已存在且内容不同",
                "sourceExists": source.exists(),
                "destinationType": _path_kind(destination),
            })
        if conflicts:
            rows.append({
                "module": manifest.get("module") or name,
                "id": name,
                "migratedAt": manifest.get("migrated_at") or "",
                "conflicts": conflicts[:500],
                "conflictCount": len(conflicts),
                "canRetry": any(item["sourceExists"] and _migration_source_allowed(Path(item["source"]), home_path)
                                for item in conflicts),
            })
    return {"total": len(rows), "modules": rows}


def _migration_pairs(module: str, home_path: Path) -> list[tuple[Path, Path]]:
    directory = home_path / "logs" / "migrations"
    state = _migration_json(directory / f"{module}.state.json")
    manifest = _migration_json(directory / f"{module}.json")
    raw_pairs = state.get("pairs") or manifest.get("pairs")
    if not raw_pairs:
        sources = [Path(str(item.get("source") or "")) for item in manifest.get("entries") or []
                   if isinstance(item, dict) and item.get("source")]
        raw_pairs = []
        for item in manifest.get("entries") or []:
            if not isinstance(item, dict) or not item.get("source") or not item.get("destination"):
                continue
            source = Path(str(item["source"]))
            if any(other != source and _inside(source, other) for other in sources):
                continue
            raw_pairs.append({"source": str(source), "destination": str(item["destination"])})
    pairs = []
    for item in raw_pairs:
        if not isinstance(item, dict):
            raise ValueError("迁移记录格式无效")
        source = Path(str(item.get("source") or ""))
        destination = Path(str(item.get("destination") or ""))
        if not source.is_absolute() or not destination.is_absolute() or _is_link(source):
            raise ValueError("迁移记录缺少绝对路径或来源为链接")
        if not _migration_source_allowed(source, home_path):
            raise ValueError("迁移来源不在当前工程或用户数据目录内")
        resolved_destination = destination.resolve()
        if resolved_destination == home_path or not _inside(resolved_destination, home_path):
            raise ValueError("迁移目标不在当前用户数据目录内")
        current = destination
        while current != home_path and _inside(current, home_path):
            if _is_link(current):
                raise ValueError("迁移目标路径包含链接")
            current = current.parent
        if _same_path(str(source.resolve()), str(resolved_destination)):
            raise ValueError("迁移源与目标相同")
        pairs.append((source, destination))
    if not pairs:
        raise ValueError("没有可重试的迁移来源，请重新打开对应工具触发迁移")
    return pairs


def retry_migration(module: str, home: str | None = None) -> dict:
    home_path = Path(home or user_data_dir()).resolve()
    name = _migration_name(module)
    pairs = _migration_pairs(name, home_path)
    copied = migrate_legacy_paths(name, pairs, home=str(home_path))
    return {"module": name, "copied": copied, **migration_conflicts(name, str(home_path))}


def migrate_project_user_data(project_dir: str, home: str | None = None) -> list[str]:
    """把工程里已有的个人数据复制到用户目录；源副本保留，目标不覆盖。"""
    home = home or user_data_dir()
    if _same_path(project_dir, home):
        return []
    pairs = [(src_rel, dst_rel) for src_rel, dst_rel, _is_dir in _MOVES]
    log_dst = Path(home) / "logs"
    log_sources = [Path(project_dir)]
    data_dir = Path(project_dir) / "data"
    if data_dir.is_dir():
        log_sources.append(data_dir)
    for folder in log_sources:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".log"):
                continue
            if name.startswith("cli-"):
                destination = log_dst / "cli" / name
            elif name.startswith("comfyui-"):
                destination = log_dst / "comfyui" / name
            else:
                destination = log_dst / name
            pairs.append((folder / name, destination))
    return migrate_legacy_paths("project-user-data", pairs, project_dir=project_dir, home=home)


# ═══════════════════════════════════════════════════════════════════════
# 角色 / 能力域统一布局（2026-11-29）
# ═══════════════════════════════════════════════════════════════════════
# 角色全局共用：角色域数据只认这一份 ability-library，不再按账号分叉。
# 键是逻辑名，业务模块只依赖键、不自己拼路径字符串（配置缝 + 接口缝）；
# 将来新增数据类型 = 加一个键，不用改业务代码。
ABILITY_LAYOUT = {
    "library": "",
    "personas_file": "personas.json",
    "personas": "personas",
    "skills": "skills",
    "refs": "refs",
    "thumbnails": "thumbnails",
    "growth": "growth",
    "schedules": "schedules",
    "party_runs": "party-runs",
    "template_packs": "agent-template-packs",
    "parties": "parties.json",
    "auto_memory": "auto-memory.json",
    "archive_summaries": "archive-summaries",
    "provider_credentials": "credentials/api-provider-keys.json",
    "smart_prompt_config": "smart-prompt/config.json",
    "smart_prompt_presets": "smart-prompt/presets",
    "knowledge": "knowledge",
    "prompt_templates": "prompt-templates/custom",
}


def ability_path(root, key):
    """从 USER_DATA_DIR 取绝对路径。root 必须显式传，测试覆盖 main.USER_DATA_DIR 才有效。"""
    rel = ABILITY_LAYOUT[key]  # 键写错立刻暴露，不静默兜底
    parts = rel.split("/") if rel else []
    return os.path.join(str(root), "ability-library", *parts)


def ability_subpath(library_root, key):
    """已知 ability-library 根时取其下的路径（后台线程拿不到请求上下文时用）。"""
    rel = ABILITY_LAYOUT[key]
    parts = rel.split("/") if rel else []
    return os.path.join(str(library_root), *parts)


def _copy_into(src, dst):
    """复制且绝不覆盖目标；返回是否真的复制了。"""
    if not src.is_file() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def _copy_tree_into(src, dst):
    """递归复制目录，跳过已存在的文件；返回是否有复制动作。"""
    if not src.is_dir():
        return False
    dst.mkdir(parents=True, exist_ok=True)
    copied = False
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            copied = _copy_tree_into(item, target) or copied
        else:
            copied = _copy_into(item, target) or copied
    return copied


def migrate_legacy_persona_data(root=None):
    """一次性把旧 accounts/*/ 里的角色域数据复制进统一布局。

    只复制不搬走：旧目录原样保留，随时可回退；目标已存在则跳过，不覆盖新数据。
    写 .persona-layout-migrated 标记防重复；返回迁移报告（相对路径列表）。
    """
    root = Path(root or user_data_dir())
    library = Path(ability_path(root, "library"))
    marker = library / ".persona-layout-migrated"
    if marker.exists():
        return []
    library.mkdir(parents=True, exist_ok=True)
    moved = []

    def note(label, ok):
        if ok:
            moved.append(label)

    # admin 优先：多个账号存了同一角色时，以主账号那份为准
    accounts = sorted((p for p in (root / "accounts").glob("*") if p.is_dir()),
                      key=lambda p: (p.name != "admin", p.name))
    personas_dir = Path(ability_subpath(library, "personas"))
    for account in accounts:
        memories = account / "persona-memories"
        if memories.is_dir():
            for src in memories.iterdir():
                folder = personas_dir / src.stem
                if src.suffix == ".json":
                    note(f"personas/{src.stem}/memory.json", _copy_into(src, folder / "memory.json"))
                elif src.suffix == ".desk":
                    note(f"personas/{src.stem}/desk.json", _copy_into(src, folder / "desk.json"))
                elif src.suffix == ".files" and src.is_dir():
                    note(f"personas/{src.stem}/files", _copy_tree_into(src, folder / "files"))
        for old_name, key in (("agent-schedules", "schedules"),
                              ("party-runs", "party_runs"),
                              ("agent-template-packs", "template_packs")):
            src_dir = account / old_name
            if not src_dir.is_dir():
                continue
            dest = Path(ability_subpath(library, key))
            for src in src_dir.iterdir():
                label = f"{ABILITY_LAYOUT[key]}/{src.name}"
                if src.is_dir():
                    note(label, _copy_tree_into(src, dest / src.name))
                elif src.suffix == ".json":
                    note(label, _copy_into(src, dest / src.name))
        note("auto-memory.json",
             _copy_into(account / "auto-memory.json", Path(ability_path(root, "auto_memory"))))
        note("smart-prompt/config.json",
             _copy_into(account / "smart-prompt-config.json",
                        Path(ability_path(root, "smart_prompt_config"))))
        note("smart-prompt/presets",
             _copy_tree_into(account / "smart-prompt-presets",
                             Path(ability_path(root, "smart_prompt_presets"))))

    # 用户目录里的历史扁平位置，同样收回统一布局（同样只复制）
    note("smart-prompt/config.json",
         _copy_into(root / "smart-prompt-config.json",
                    Path(ability_path(root, "smart_prompt_config"))))
    note("smart-prompt/presets",
         _copy_tree_into(root / "smart-prompt-presets",
                         Path(ability_path(root, "smart_prompt_presets"))))
    note("smart-prompt/presets",
         _copy_tree_into(library / "smart-prompt-presets",
                         Path(ability_path(root, "smart_prompt_presets"))))

    marker.write_text("persona-layout-v1\n", encoding="utf-8")
    return moved
