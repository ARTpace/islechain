"""Provider config rules; no dependency on FastAPI's entry module."""
import json
import os
import re
from pathlib import Path

from core.json_store import atomic_write_json
from core.model_names import auto_labels
from core.user_paths import user_data_dir
from providers.catalog import MODELSCOPE_DEFAULT_LORAS

IMAGE_REQUEST_MODES = {"openai", "openai-json", "openai-video-proxy", "openai-responses", "openai-async-image"}
PROVIDER_CONFIG_VERSION = 1


class ProviderConfigError(ValueError):
    pass


def provider_protocol(provider):
    return str((provider or {}).get("protocol") or "openai").strip().lower()


def normalize_image_request_mode(mode):
    """统一 image_request_mode 值"""
    m = str(mode or "").strip().lower()
    return m if m in IMAGE_REQUEST_MODES else "openai"

def provider_key_env(provider_id):
    """生成提供商 API Key 的环境变量名"""
    return f"{provider_id.upper()}_API_KEY"


def validate_provider_ids(providers):
    names = {}
    for provider in providers:
        provider_id = str(provider.get("id") or "")
        if not re.fullmatch(r"[\w-]+", provider_id):
            raise ProviderConfigError("API 平台 ID 无效")
        name = provider_key_env(provider_id)
        folded = name.casefold()
        if folded in names:
            raise ProviderConfigError("API 平台 ID 或凭据名称冲突")
        names[folded] = provider_id

def clean_model_labels(raw, models):
    if not isinstance(raw, dict):
        return {}
    allowed = {str(model).strip() for model in (models or []) if str(model).strip()}
    labels = {}
    for key, value in raw.items():
        model = str(key or "").strip()
        name = str(value or "").strip()[:40]
        if model in allowed and name:
            labels[model] = name
    return labels

def normalize_provider(data):
    """规范化提供商数据"""
    image_models = data.get("image_models") or []
    chat_models = data.get("chat_models") or []
    video_models = data.get("video_models") or []
    return {
        "id": data.get("id", "").strip(),
        "name": data.get("name", "").strip(),
        "base_url": data.get("base_url", "").strip(),
        "protocol": data.get("protocol", "openai"),
        "model_capabilities": data.get("model_capabilities") or {},
        "image_request_mode": normalize_image_request_mode(data.get("image_request_mode", "")),
        "image_models": image_models,
        "chat_models": chat_models,
        "video_models": video_models,
        "model_labels": clean_model_labels(data.get("model_labels"), list(image_models) + list(chat_models) + list(video_models)),
        "ms_loras": data.get("ms_loras") or [],
        "rh_apps": data.get("rh_apps") or [],
        "rh_workflows": data.get("rh_workflows") or [],
        "image_generation_endpoint": data.get("image_generation_endpoint") or "",
        "image_edit_endpoint": data.get("image_edit_endpoint") or "",
        "volc_project_name": str(data.get("volc_project_name") or "").strip(),
        "volc_region": str(data.get("volc_region") or "").strip(),
        "primary": bool(data.get("primary", False)),
        "enabled": bool(data.get("enabled", True)),
    }

def public_provider(provider, *, read_key, visitor=False):
    """返回公开的提供商信息(隐藏 API Key)"""
    env_key = provider_key_env(provider["id"])
    has_key = bool(read_key(env_key))
    provider_id = provider["id"]
    return {
        "id": provider["id"],
        "name": provider["name"],
        "base_url": provider["base_url"],
        "protocol": provider["protocol"],
        "model_capabilities": provider.get("model_capabilities") or {},
        "image_request_mode": normalize_image_request_mode(provider.get("image_request_mode", "")),
        "image_models": provider["image_models"] or (["gpt-image-2"] if provider_protocol(provider) == "codex" else []),
        "chat_models": provider["chat_models"],
        "video_models": provider.get("video_models") or [],
        "model_labels": provider.get("model_labels") or {},
        # 自动显示名：设置页留空也能有可读名字，前端只在没有手填标签时才用
        "model_labels_auto": auto_labels(
            list(provider["image_models"] or [])
            + list(provider["chat_models"] or [])
            + list(provider.get("video_models") or [])
        ),
        "ms_loras": provider.get("ms_loras") or [],
        "volc_project_name": provider.get("volc_project_name") or "",
        "volc_region": provider.get("volc_region") or "",
        "has_rh_free_key": has_key if provider_id == "runninghub" else False,
        "has_rh_wallet_key": bool(read_key("RUNNINGHUB_WALLET_API_KEY")) if provider_id == "runninghub" else False,
        "has_volc_ak": bool(read_key("VOLCENGINE_AK")) if provider_id == "volcengine" else False,
        "has_volc_sk": bool(read_key("VOLCENGINE_SK")) if provider_id == "volcengine" else False,
        "primary": provider["primary"],
        "enabled": provider["enabled"],
        "has_key": has_key,
        "key_env": env_key,
    }


class ProviderStore:
    def __init__(self, path=None, app_dir=None):
        self.path = str(path or Path(user_data_dir()) / 'api_providers.json')
        self.app_dir = Path(app_dir or Path(__file__).resolve().parent.parent)

    def migrate(self):
        legacy = self.app_dir / 'api_providers.json'
        if os.path.exists(self.path) or not legacy.exists():
            return
        try:
            data = json.loads(legacy.read_text(encoding='utf-8'))
            if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
                raise ProviderConfigError('旧 API 平台配置结构损坏，请保留原文件后检查')
            if data:
                try:
                    normalized = [normalize_provider(item) for item in data]
                    validate_provider_ids(normalized)
                except ProviderConfigError:
                    raise
                except (AttributeError, TypeError, ValueError):
                    raise ProviderConfigError('旧 API 平台配置结构损坏，请保留原文件后检查') from None
                atomic_write_json(self.path, self._envelope(normalized), ensure_ascii=False, indent=2)
        except ProviderConfigError:
            raise
        except Exception:
            raise ProviderConfigError('旧 API 平台配置迁移失败，请检查文件权限') from None

    def _load_existing(self):
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, encoding='utf-8') as handle:
                stored = json.load(handle)
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ProviderConfigError('API 平台配置损坏，请保留原文件后恢复') from None
        if isinstance(stored, list):
            data = stored
        elif (isinstance(stored, dict) and type(stored.get('version')) is int
              and stored['version'] == PROVIDER_CONFIG_VERSION and isinstance(stored.get('providers'), list)):
            data = stored['providers']
        else:
            raise ProviderConfigError('API 平台配置版本或结构不受支持，请保留原文件后升级')
        if any(not isinstance(provider, dict) for provider in data):
            raise ProviderConfigError('API 平台配置结构损坏，请保留原文件后恢复')
        try:
            normalized = [normalize_provider(provider) for provider in data]
            validate_provider_ids(normalized)
        except ProviderConfigError:
            raise
        except (AttributeError, TypeError, ValueError):
            raise ProviderConfigError('API 平台配置结构损坏，请保留原文件后恢复') from None
        normalized, changed = ensure_builtin_providers(normalized)
        if changed or normalized != data:
            atomic_write_json(self.path, self._envelope(normalized), ensure_ascii=False, indent=2)
        return normalized

    def load(self):
        self.migrate()
        return self._load_existing()

    @staticmethod
    def _envelope(providers):
        return {'version': PROVIDER_CONFIG_VERSION, 'providers': providers}

    def save(self, providers):
        if not isinstance(providers, list) or any(not isinstance(provider, dict) for provider in providers):
            raise ProviderConfigError('API 平台配置格式无效')
        try:
            normalized = [normalize_provider(provider) for provider in providers]
            validate_provider_ids(normalized)
        except ProviderConfigError:
            raise
        except (AttributeError, TypeError, ValueError):
            raise ProviderConfigError('API 平台配置格式无效') from None
        atomic_write_json(self.path, self._envelope(normalized), ensure_ascii=False, indent=2)


def ensure_builtin_providers(providers):
    changed = False
    for provider in providers:
        if provider.get('id') == 'modelscope' and not provider.get('ms_loras'):
            provider['ms_loras'] = [dict(item) for item in MODELSCOPE_DEFAULT_LORAS]
            changed = True
    return providers, changed
