"""
preset.py — 预设管理
====================
职责：预设的 CRUD、分组、排序、复制、导入导出。

存储结构：
    prompt/presets/                  — 内置只读基线
    <用户数据>/ability-library/smart-prompt/presets/ — 用户覆盖层

与旧版 smart-prompt-config.json 的关系：
    preset_id 不再混在 config 文件中，统一由用户索引维护。

新旧数据迁移：
    首次运行时复制旧 smart-prompt-presets/*.json 到用户覆盖层。
"""

import json
import os
import uuid
from pathlib import Path
from typing import Optional, List, Dict, Any

# ── 路径 ──────────────────────────────────────────────────────────────
MODULE_DIR = Path(__file__).resolve().parent
BUILTIN_PRESETS_DIR = MODULE_DIR / "presets"
BUILTIN_INDEX_PATH = BUILTIN_PRESETS_DIR / "index.json"
import sys
_ROOT = str(MODULE_DIR.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from core.user_paths import ability_path, migrate_legacy_paths, user_data_dir
_USER_DATA = Path(user_data_dir())
PRESETS_DIR = Path(ability_path(_USER_DATA, "smart_prompt_presets"))
INDEX_PATH = PRESETS_DIR / "index.json"
OLD_PRESETS_DIR = _USER_DATA / "smart-prompt-presets"
OLD_CONFIG_PATH = _USER_DATA / "smart-prompt-config.json"
if OLD_PRESETS_DIR.is_dir() and not INDEX_PATH.exists():
    migrate_legacy_paths("smart-prompt-presets", [(OLD_PRESETS_DIR, PRESETS_DIR)])


# ═══════════════════════════════════════════════════════════════════════
#  内部工具函数
# ═══════════════════════════════════════════════════════════════════════

def _empty_index() -> dict:
    return {"groups": [], "preset_order": [], "selected_preset_id": ""}


def _read_builtin_index() -> dict:
    try:
        data = json.loads(BUILTIN_INDEX_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else _empty_index()
    except (OSError, ValueError):
        return _empty_index()


def _ensure_index():
    """创建用户索引；内置顺序作为基线，但不继承内置选中项。"""
    PRESETS_DIR.mkdir(parents=True, exist_ok=True)
    if INDEX_PATH.exists():
        return

    builtin = _read_builtin_index()
    index = {
        "groups": list(builtin.get("groups") or []),
        "preset_order": list(builtin.get("preset_order") or []),
        "selected_preset_id": "",
    }
    if OLD_PRESETS_DIR.is_dir():
        _migrate_old_presets(index)
    if not index["preset_order"]:
        default_preset = _create_default_preset()
        _write_preset(default_preset)
        index["preset_order"].append(default_preset["id"])

    for config_path in (Path(ability_path(_USER_DATA, "smart_prompt_config")), OLD_CONFIG_PATH):
        try:
            selected = json.loads(config_path.read_text(encoding="utf-8")).get("preset_id", "")
            if selected:
                index["selected_preset_id"] = selected
                break
        except (OSError, ValueError, AttributeError):
            pass
    _write_index(index)


def _migrate_old_presets(index: dict):
    """把旧版平铺预设复制到用户覆盖层，不覆盖已有文件。"""
    for path in sorted(OLD_PRESETS_DIR.glob("*.json")):
        if path.name == "index.json":
            continue
        try:
            preset = json.loads(path.read_text(encoding="utf-8"))
            preset.setdefault("tags", ["迁移（旧版）"])
            preset.setdefault("sort_order", len(index["preset_order"]))
            preset.setdefault("updated_at", preset.get("created_at", ""))
            target = PRESETS_DIR / path.name
            if not target.exists():
                _write_preset(preset)
            preset_id = preset.get("id", path.stem)
            if preset_id not in index["preset_order"]:
                index["preset_order"].append(preset_id)
        except (OSError, ValueError, TypeError):
            continue


def _read_index() -> dict:
    _ensure_index()
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("groups", [])
            data.setdefault("preset_order", [])
            data.setdefault("selected_preset_id", "")
            return data
    except (OSError, ValueError):
        pass
    return _empty_index()


def _write_index(index: dict):
    PRESETS_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


def _preset_path(directory: Path, preset_id: str) -> Path:
    if not preset_id or preset_id in (".", "..") or "/" in preset_id or "\\" in preset_id:
        raise ValueError("预设 ID 不能包含路径分隔符")
    return directory / f"{preset_id}.json"


def _read_preset(preset_id: str) -> Optional[dict]:
    """用户覆盖优先，未覆盖时读取内置基线。"""
    try:
        for directory in (PRESETS_DIR, BUILTIN_PRESETS_DIR):
            path = _preset_path(directory, preset_id)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        return None
    return None


def _write_preset(preset: dict):
    path = _preset_path(PRESETS_DIR, preset["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(preset, ensure_ascii=False, indent=2), encoding="utf-8")


def _create_default_preset() -> dict:
    """创建默认预设"""
    return {
        "id": "default",
        "name": "Anima",
        "description": "默认的 Anima 标签生成预设",
        "tags": [],
        "sort_order": 0,
        "output_format": "tag",
        "temperature": 0.3,
        "max_tokens": 1024,
        "quality_tags": "masterpiece, best quality, ultra detailed, highres",
        "negative_default": "worst quality, low quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, cropped, lowres, blurry",
        "system_prompt": "",
        "is_default": True,
        "created_at": "",
        "updated_at": "",
    }


# ═══════════════════════════════════════════════════════════════════════
#  公开 API
# ═══════════════════════════════════════════════════════════════════════

def list_presets() -> List[dict]:
    """
    获取预设列表（含分组信息，按 sort_order 排序）。

    Returns:
        [
            {
                "id": "...", "name": "...", "tags": [...], "sort_order": 0,
                "groups": ["组名1", ...],  # 该预设所在的分组名
                ...
            },
            ...
        ]
    """
    _ensure_index()
    index = _read_index()
    groups = {}
    for group in list(_read_builtin_index().get("groups") or []) + list(index.get("groups") or []):
        if isinstance(group, dict) and group.get("id"):
            groups[group["id"]] = group.get("name", group["id"])

    ordered_ids = list(dict.fromkeys(
        list(index.get("preset_order") or []) + list(_read_builtin_index().get("preset_order") or [])))
    for directory in (PRESETS_DIR, BUILTIN_PRESETS_DIR):
        for path in sorted(directory.glob("*.json")):
            if path.stem != "index" and path.stem not in ordered_ids:
                ordered_ids.append(path.stem)

    presets = []
    for preset_id in ordered_ids:
        preset = _read_preset(preset_id)
        if preset:
            preset["groups"] = [groups.get(tag, tag) for tag in preset.get("tags", [])]
            presets.append(preset)
    return presets


def get_preset(preset_id: str) -> Optional[dict]:
    """获取单个预设"""
    return _read_preset(preset_id)


def create_preset(data: dict) -> dict:
    """
    创建预设。

    Args:
        data: 预设数据。至少需要 name，其他字段可选，都有默认值。

    Returns:
        创建后的预设 dict（含生成的 id）
    """
    _ensure_index()
    index = _read_index()

    preset = {
        "id": data.get("id", "preset-" + uuid.uuid4().hex[:8]),
        "name": data.get("name", "新预设"),
        "description": data.get("description", ""),
        "tags": data.get("tags", []),
        "sort_order": data.get("sort_order", len(index["preset_order"])),
        "output_format": data.get("output_format", "tag"),
        "temperature": data.get("temperature", 0.3),
        "max_tokens": data.get("max_tokens", 1024),
        "quality_tags": data.get("quality_tags", "masterpiece, best quality, ultra detailed, highres"),
        "negative_default": data.get("negative_default", "worst quality, low quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, cropped, lowres, blurry"),
        "system_prompt": data.get("system_prompt", ""),
        "is_default": data.get("is_default", False),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
    }

    _write_preset(preset)

    # 追加到索引 order
    if preset["id"] not in index["preset_order"]:
        index["preset_order"].append(preset["id"])
        _write_index(index)

    return preset


def update_preset(preset_id: str, data: dict) -> Optional[dict]:
    """
    更新预设。
    支持 _sync_groups 和 _sync_groups_order 字段，用于从预设 API 同步分组数据。

    Args:
        preset_id: 预设 ID
        data: 要更新的字段（只更新提供的字段，不覆盖其他）

    Returns:
        更新后的预设，或 None（预设不存在）
    """
    preset = _read_preset(preset_id)
    if not preset:
        return None

    # 分组同步（通过预设 API 的副作用保存分组数据）
    if "_sync_groups" in data:
        index = _read_index()
        index["groups"] = data["_sync_groups"]
        _write_index(index)
        data.pop("_sync_groups", None)

    # 只更新提供的字段
    # [2026-07-28] 移除 provider_id / model_mode - 改全局统一配置
    for key in ("name", "description", "tags", "sort_order",
                 "output_format", "temperature", "max_tokens", "quality_tags",
                 "negative_default", "system_prompt", "is_default"):
        if key in data:
            preset[key] = data[key]

    # [2026-07-28] 强制清理 preset 中的 provider_id，避免旧数据覆盖全局模型选择
    preset.pop("provider_id", None)

    preset["updated_at"] = data.get("updated_at", preset.get("updated_at", ""))

    _write_preset(preset)
    return preset


def delete_preset(preset_id: str) -> bool:
    """
    删除预设。不允许删除 default 预设。

    Returns:
        True 删除成功，False 删除失败（预设不存在 或 不允许删除）
    """
    if preset_id == "default":
        return False

    try:
        path = _preset_path(PRESETS_DIR, preset_id)
    except ValueError:
        return False
    if not path.is_file():
        return False

    path.unlink()
    index = _read_index()
    if preset_id in index["preset_order"]:
        index["preset_order"].remove(preset_id)
        _write_index(index)
    return True


def duplicate_preset(preset_id: str, new_name: Optional[str] = None) -> Optional[dict]:
    """
    复制预设。

    Args:
        preset_id: 被复制的预设 ID
        new_name: 新预设名称（自动生成如果未提供）

    Returns:
        新建的预设，或 None（源预设不存在）
    """
    source = _read_preset(preset_id)
    if not source:
        return None

    new_id = "preset-" + uuid.uuid4().hex[:8]
    new_preset = {k: v for k, v in source.items()}
    new_preset["id"] = new_id
    new_preset["name"] = new_name or f"{source.get('name', '预设')}（副本）"
    new_preset["sort_order"] = source.get("sort_order", 0) + 1
    new_preset["is_default"] = False
    new_preset["created_at"] = ""
    new_preset["updated_at"] = ""

    return create_preset(new_preset)


def export_presets(filter_tags: Optional[List[str]] = None) -> dict:
    """
    导出预设。

    Args:
        filter_tags: 可选，只导出包含指定标签的预设。None 表示全部导出。

    Returns:
        {"presets": [...], "groups": [...]}
    """
    _ensure_index()
    presets = list_presets()

    if filter_tags:
        presets = [p for p in presets if any(t in p.get("tags", []) for t in filter_tags)]

    index = _read_index()
    return {
        "presets": presets,
        "groups": index.get("groups", []),
    }


def import_presets(data: dict, mode: str = "merge") -> int:
    """
    导入预设。

    Args:
        data: 导出的预设数据（export_presets 的输出格式）
        mode: "merge" — 合并（同名 ID 覆盖）
              "replace" — 替换（清空全部后导入）

    Returns:
        导入的预设数量
    """
    imported = data.get("presets", [])
    if not imported:
        return 0

    _ensure_index()
    index = _read_index()

    if mode == "replace":
        for path in PRESETS_DIR.glob("*.json"):
            if path.name != "index.json":
                path.unlink()
        index["preset_order"] = ["default"]
        index["groups"] = []

    count = 0
    for preset_data in imported:
        preset_id = preset_data.get("id", "")
        if not preset_id:
            continue
        try:
            _write_preset(preset_data)
        except (ValueError, KeyError, TypeError):
            continue
        if preset_id not in index["preset_order"]:
            index["preset_order"].append(preset_id)
        count += 1

    # 合并分组
    imported_groups = data.get("groups", [])
    for g in imported_groups:
        if g not in index.get("groups", []):
            index.setdefault("groups", []).append(g)

    _write_index(index)
    return count


def reorder_presets(preset_ids: List[str]):
    """
    批量更新预设排序。

    Args:
        preset_ids: 排序后的预设 ID 列表
    """
    _ensure_index()
    index = _read_index()
    index["preset_order"] = list(dict.fromkeys(preset_ids))
    _write_index(index)


def get_selected_preset_id() -> str:
    """获取当前账号选中的预设 ID"""
    try:
        import main as _m
        path = _m.smart_prompt_config_path()
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as handle:
                chosen = json.load(handle).get("preset_id") or ""
            if chosen:
                return chosen
    except Exception:
        pass
    index = _read_index()
    return index.get("selected_preset_id", "")


def set_selected_preset_id(preset_id: str):
    """把当前选中的预设记在账号自己的配置里"""
    try:
        import main as _m
        path = _m.smart_prompt_config_path()
        data = {}
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as handle:
                loaded = json.load(handle)
                if isinstance(loaded, dict):
                    data = loaded
        data["preset_id"] = preset_id
        _m.atomic_write_json(path, data, ensure_ascii=False, indent=2)
        return
    except Exception:
        pass
    index = _read_index()
    index["selected_preset_id"] = preset_id
    _write_index(index)


def create_group(group_id: str, group_name: str):
    """创建分组"""
    _ensure_index()
    index = _read_index()
    groups = index.get("groups", [])
    if not isinstance(groups, list):
        groups = []
    if not any(g.get("id") == group_id for g in groups):
        groups.append({"id": group_id, "name": group_name})
    index["groups"] = groups
    _write_index(index)


def delete_group(group_id: str):
    """删除分组"""
    _ensure_index()
    index = _read_index()
    index["groups"] = [g for g in index.get("groups", []) if g.get("id") != group_id]
    _write_index(index)


def update_group(group_id: str, data: dict):
    """更新分组名称"""
    _ensure_index()
    index = _read_index()
    groups = index.get("groups", [])
    for g in groups:
        if g.get("id") == group_id:
            if "name" in data:
                g["name"] = data["name"]
            break
    index["groups"] = groups
    _write_index(index)


def reorder_groups(ids: list):
    """重新排序分组"""
    _ensure_index()
    index = _read_index()
    old = {g["id"]: g for g in index.get("groups", [])}
    ordered = []
    for gid in ids:
        if gid in old:
            ordered.append(old[gid])
    # 保持未在 ids 中的分组
    for g in index.get("groups", []):
        if g["id"] not in ids:
            ordered.append(g)
    index["groups"] = ordered
    _write_index(index)
