"""One place that decides which matting backend to use and falls back in order.

Backends: comfyui (existing flow, orchestrated in core/image_cutout.py), onnx
(local onnxruntime) and remote (cloud HTTP). Opt out or reorder them in
`<user data>/cutout-settings.json`.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import httpx

from core import cutout_onnx, cutout_remote

DEFAULTS = {'order': ['comfyui', 'onnx', 'remote'], 'onnx_model': '', 'remote': {'provider': 'removebg'}}
_cache: dict = {'stamp': None, 'value': None}
_lock = threading.Lock()


def settings_path() -> Path:
    from core.user_paths import user_data_dir
    return Path(user_data_dir()) / 'cutout-settings.json'


def settings() -> dict:
    path = settings_path()
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return dict(DEFAULTS)
    with _lock:
        if _cache['stamp'] == stamp:
            return _cache['value']
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raw = {}
        merged = {**DEFAULTS, **{k: v for k, v in raw.items() if v not in (None, '')}}
        merged['order'] = [name for name in merged.get('order') or DEFAULTS['order'] if name in ('comfyui', 'onnx', 'remote')]
        _cache.update(stamp=stamp, value=merged)
        return merged


def write_settings(patch: dict) -> dict:
    current = settings()
    merged = {**current, **{k: v for k, v in (patch or {}).items() if v is not None}}
    if isinstance(patch, dict) and isinstance(patch.get('remote'), dict):
        merged['remote'] = {**current.get('remote', {}), **patch['remote']}
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding='utf-8')
    _cache['stamp'] = None
    return settings()


def _comfyui_ready(timeout: float = 2.0) -> tuple[bool, str]:
    try:
        import main
        address = getattr(main, 'COMFYUI_ADDRESS', '')
    except Exception:
        address = ''
    if not address:
        return False, '未配置 ComfyUI 地址'
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.get('http://' + address + '/queue')
        if response.status_code == 200:
            return True, address
        return False, f'ComfyUI 返回 {response.status_code}'
    except Exception as exc:
        return False, f'ComfyUI 掉线（{type(exc).__name__}）'


def status(timeout: float = 2.0) -> dict:
    order = settings()['order']
    comfy_ok, comfy_detail = _comfyui_ready(timeout) if 'comfyui' in order else (False, '已停用')
    onnx_models = cutout_onnx.describe()
    onnx_ok = any(item['ready'] for item in onnx_models)
    remote_spec = cutout_remote.resolve(settings().get('remote'))
    return {
        'order': order,
        'backends': [
            {'id': 'comfyui', 'label': 'ComfyUI（RMBG / BiRefNet / SAM3）', 'ready': comfy_ok,
             'detail': comfy_detail},
            {'id': 'onnx', 'label': '本地 ONNX（onnxruntime，离线可用）', 'ready': onnx_ok,
             'detail': f'已下载 {sum(m["ready"] for m in onnx_models)}/{len(onnx_models)} 个模型',
             'models': onnx_models},
            {'id': 'remote', 'label': '云端抠图接口', 'ready': bool(remote_spec),
             'detail': (remote_spec.get('label') or remote_spec['provider']) if remote_spec else '未配置 API Key'},
        ],
    }


def run(image_bytes: bytes, prompt: str = '', prefer: str = '', skip: tuple[str, ...] = ('comfyui',)) -> dict:
    """Try the configured backends in order; return the first PNG produced."""
    config = settings()
    order = [name for name in config['order'] if name not in skip]
    if prefer and prefer in order:
        order.remove(prefer)
        order.insert(0, prefer)
    errors: list[str] = []
    for backend in order:
        started = time.time()
        try:
            if backend == 'onnx':
                png, engine = cutout_onnx.run(image_bytes, config.get('onnx_model') or '')
                return {'png': png, 'backend': 'onnx', 'engine': engine, 'elapsed': round(time.time() - started, 2)}
            if backend == 'remote':
                png, engine = cutout_remote.run(image_bytes, config.get('remote'))
                return {'png': png, 'backend': 'remote', 'engine': engine, 'elapsed': round(time.time() - started, 2)}
        except Exception as exc:  # a broken backend must never block the next one
            errors.append(f'{backend}: {exc}')
    raise RuntimeError('；'.join(errors) or '没有可用的抠图后端')
