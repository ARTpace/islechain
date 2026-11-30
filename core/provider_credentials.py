"""Versioned provider credential vault backed by the operating system key store."""
import json
import os
import re
from pathlib import Path

from core.json_store import atomic_write_json, atomic_write_text
from core.node_credentials import protect, unprotect
from core.user_paths import ability_path, user_data_dir

VAULT_VERSION = 1
_CONTEXT_PREFIX = "islechain:provider-api-key:v1:"
_SENSITIVE_SUFFIXES = (
    "API_KEY", "APIKEY", "ACCESS_KEY", "PRIVATE_KEY", "SECRET_KEY",
    "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL", "CREDENTIALS",
    "_AK", "_SK",
)


class CredentialStoreError(ValueError):
    pass


def is_sensitive_key(env_key):
    key = str(env_key or "").strip().upper()
    return key in {"AK", "SK"} or key.endswith(_SENSITIVE_SUFFIXES)


def provider_credentials_path(root=None):
    return Path(ability_path(root or user_data_dir(), "provider_credentials"))


def _validate_key(env_key):
    key = str(env_key or "").strip()
    if not key or "=" in key or any(ord(char) < 32 for char in key):
        raise ValueError("凭据名称无效")
    return key


def _empty_vault():
    return {"version": VAULT_VERSION, "credentials": {}, "revoked": []}


def load_vault(path):
    path = Path(path)
    if not path.exists():
        return _empty_vault()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise CredentialStoreError("凭据库损坏，请保留原文件后重新绑定凭据") from None
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != VAULT_VERSION:
        raise CredentialStoreError("凭据库版本不受支持，请保留原文件后升级")
    credentials = data.get("credentials")
    if not isinstance(credentials, dict):
        raise CredentialStoreError("凭据库结构损坏，请保留原文件后重新绑定凭据")
    for key, record in credentials.items():
        try:
            _validate_key(key)
        except ValueError:
            raise CredentialStoreError("凭据库结构损坏，请保留原文件后重新绑定凭据") from None
        if not isinstance(record, dict) or record.get("storage") != "windows-dpapi-v1":
            raise CredentialStoreError("凭据库包含不受支持的记录，请保留原文件后重新绑定凭据")
    revoked = data.get("revoked", [])
    if not isinstance(revoked, list):
        raise CredentialStoreError("凭据库结构损坏，请保留原文件后重新绑定凭据")
    for key in revoked:
        try:
            _validate_key(key)
        except ValueError:
            raise CredentialStoreError("凭据库结构损坏，请保留原文件后重新绑定凭据") from None
    data["revoked"] = list(dict.fromkeys(revoked))
    return data


def _read_legacy(env_file, env_key):
    path = Path(env_file)
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise CredentialStoreError("旧凭据配置无法读取，请检查文件权限") from None
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().upper() == env_key.upper():
            return value.strip().strip('"').strip("'")
    return ""


def _remove_legacy(env_file, env_key):
    path = Path(env_file)
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    except (OSError, UnicodeError):
        raise CredentialStoreError("旧凭据配置无法读取，请检查文件权限") from None
    kept = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key.upper() == env_key.upper():
                continue
        kept.append(line)
    if len(kept) != len(lines):
        atomic_write_text(path, "".join(kept), encoding="utf-8")


def resolve(env_key, *, vault_path, env_file, environment=None):
    key = _validate_key(env_key)
    environment = os.environ if environment is None else environment
    vault = load_vault(vault_path)
    if key in vault["revoked"]:
        return ""
    record = vault["credentials"].get(key)
    if record is not None:
        try:
            return unprotect(record, _CONTEXT_PREFIX + key)
        except ValueError:
            raise CredentialStoreError("凭据无法解密，请在原系统用户下重新绑定") from None
    return str(environment.get(key, "") or "").strip() or _read_legacy(env_file, key)


def save_many(updates, *, vault_path, env_file):
    vault = load_vault(vault_path)
    changed = False
    normalized = []
    for env_key, secret in updates.items():
        key = _validate_key(env_key)
        value = str(secret or "").strip()
        normalized.append((key, value))
        if value:
            vault["credentials"][key] = protect(value, _CONTEXT_PREFIX + key)
            if key in vault["revoked"]:
                vault["revoked"].remove(key)
            changed = True
        else:
            if key not in vault["revoked"]:
                vault["revoked"].append(key)
            vault["credentials"].pop(key, None)
            changed = True
    if changed:
        atomic_write_json(vault_path, vault, ensure_ascii=False, indent=2)
    for key, _ in normalized:
        _remove_legacy(env_file, key)


def save(env_key, secret, *, vault_path, env_file):
    save_many({env_key: secret}, vault_path=vault_path, env_file=env_file)
