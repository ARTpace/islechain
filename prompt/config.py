"""
config.py — 配置管理
======================
职责：统一 provider 发现、API key 解析、配置读取。
单一来源：所有 provider 和 API key 的获取逻辑都集中在此。

不再存在的问题（vs 旧 smart_prompt.py）：
  - API key 读取逻辑重复了 3 次（load_config + generate_smart_prompt + main.py）
  - 配置散落在 api_providers.json / smart-prompt-config.json / 环境变量 三处
  - 预设的 provider_id 和全局 provider_id 互相覆盖逻辑混乱
"""

import os
import json
from pathlib import Path
from typing import Optional, Dict, Any

from core.json_store import atomic_write_json
from core.provider_credentials import provider_credentials_path, resolve as resolve_credential
from core.user_paths import user_data_dir
from providers.config import ProviderStore


# ── 路径常量 ──────────────────────────────────────────────────────────
# 所有路径基于模块所在目录（prompt/）向上取项目根
MODULE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = MODULE_DIR.parent

import sys
_ROOT = str(MODULE_DIR.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_USER_DATA = Path(user_data_dir())

API_PROVIDERS_PATH = _USER_DATA / "api_providers.json"
ENV_FILE_PATH = _USER_DATA / "api.env"
CREDENTIALS_PATH = provider_credentials_path(_USER_DATA)
SMART_CONFIG_VERSION = 1


class SmartConfigError(ValueError):
    pass


def smart_config_path() -> Path:
    """唯一来源：main 的统一布局路径；main 不可导入时回退到同一布局。"""
    try:
        import main as _m
        return Path(_m.smart_prompt_config_path())
    except Exception:
        from core.user_paths import ability_path
        return Path(ability_path(user_data_dir(), "smart_prompt_config"))


def load_smart_config() -> Dict[str, Any]:
    path = smart_config_path()
    if not path.exists():
        return {"version": SMART_CONFIG_VERSION}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise SmartConfigError("智能提示词配置损坏，请保留原文件后恢复") from None
    if (not isinstance(data, dict)
            or ("version" in data and type(data["version"]) is not int)
            or data.get("version", SMART_CONFIG_VERSION) != SMART_CONFIG_VERSION):
        raise SmartConfigError("智能提示词配置版本或结构不受支持，请保留原文件后升级")
    return data


def update_smart_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    data = load_smart_config()
    data.update(updates)
    data["version"] = SMART_CONFIG_VERSION
    atomic_write_json(smart_config_path(), data, ensure_ascii=False, indent=2)
    return data


# ── 默认值 ────────────────────────────────────────────────────────────
DEFAULT_CONFIG = {
    "base_url": "https://api.deepseek.com",
    "api_key": "",
    "model": "deepseek-chat",
    "temperature": 0.3,
    "max_tokens": 1024,
}


def resolve(preset_provider_id: Optional[str] = None) -> Dict[str, Any]:
    """
    解析最终的 LLM 配置。

    优先级（高 → 低）：
      1. preset_provider_id（预设指定的 provider）
      2. smart-prompt-config.json 中保存的全局 provider_id
      3. 第一个有可用 API key 的 provider
      4. 硬编码默认值（DEFAULT_CONFIG）

    Args:
        preset_provider_id: 预设中指定的 provider_id（如 "agnes::agnes-2.0-flash"）

    Returns:
        dict: 包含 base_url, api_key, model, temperature, max_tokens
    """
    config = DEFAULT_CONFIG.copy()

    # 步骤 1：确定要用的 provider id
    target_id = _resolve_target_provider_id(preset_provider_id)
    if not target_id:
        # 没有指定任何 provider，用第一个有 key 的
        provider = _find_first_available_provider()
        if provider:
            _apply_provider(config, provider, None)
        return config

    # 步骤 2：解析 id::model 格式
    pid, model_suffix = _parse_provider_id(target_id)

    # 步骤 3：查找 provider 并应用配置
    provider = _find_provider_by_id(pid)
    if provider:
        _apply_provider(config, provider, model_suffix)

    return config


def _resolve_target_provider_id(preset_provider_id: Optional[str]) -> Optional[str]:
    """确定最终要用的 provider id"""
    if preset_provider_id:
        return preset_provider_id
    return load_smart_config().get("provider_id") or None


def _parse_provider_id(provider_id: str):
    """解析 'agnes::agnes-2.0-flash' → ('agnes', 'agnes-2.0-flash')"""
    if '::' in provider_id:
        parts = provider_id.split('::', 1)
        return parts[0], parts[1]
    return provider_id, None


def _find_provider_by_id(pid: str) -> Optional[Dict]:
    """从 api_providers.json 中按 id 查找 provider"""
    return next((item for item in ProviderStore(API_PROVIDERS_PATH).load() if item.get("id") == pid), None)


def _find_first_available_provider() -> Optional[Dict]:
    """找到第一个有可用 API key 的 provider"""
    for provider in ProviderStore(API_PROVIDERS_PATH).load():
        if _resolve_api_key(provider.get("id", "")) and provider.get("base_url", "").strip():
            return provider
    return None


def _apply_provider(config: Dict[str, Any], provider: Dict, model_suffix: Optional[str]):
    """将 provider 的配置写入 config dict"""
    config["base_url"] = (provider.get("base_url") or "").strip().rstrip("/")
    config["api_key"] = _resolve_api_key(provider.get("id", ""))
    chat_models = provider.get("chat_models") or []

    if model_suffix:
        config["model"] = model_suffix
    elif chat_models:
        config["model"] = chat_models[0]


def _resolve_api_key(pid: str) -> str:
    """按系统凭据、进程环境、旧 api.env 的顺序解析 Provider Key。"""
    return resolve_credential(
        f"{pid.upper()}_API_KEY",
        vault_path=CREDENTIALS_PATH,
        env_file=ENV_FILE_PATH,
    )


def get_selected_provider_id() -> str:
    """获取全局配置中选中的 provider_id"""
    return load_smart_config().get("provider_id", "")


def set_selected_provider_id(provider_id: str):
    """保存全局选中的 provider_id"""
    return update_smart_config({"provider_id": provider_id})
