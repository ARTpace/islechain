"""Cloud matting fallback: call an HTTP matting service when no local engine can run.

Keeping it provider-neutral means one code path covers remove.bg, PhotoRoom, a
self-hosted rembg server, or any gateway that accepts an image and returns a PNG.
"""
from __future__ import annotations

import base64
import io
import os
from pathlib import Path

import httpx

PRESETS = {
    'removebg': {
        'label': 'remove.bg',
        'url': 'https://api.remove.bg/v1.0/removebg',
        'header': 'X-Api-Key',
        'field': 'image_file',
        'data': {'size': 'auto', 'format': 'png'},
        'key_env': 'REMOVE_BG_API_KEY',
    },
    'photoroom': {
        'label': 'PhotoRoom',
        'url': 'https://image-api.photoroom.com/v2/edit',
        'header': 'x-api-key',
        'field': 'imageFile',
        'data': {'removeBackground': 'true', 'format': 'png'},
        'key_env': 'PHOTOROOM_API_KEY',
    },
}
CUSTOM_DEFAULTS = {
    'label': '自定义抠图接口',
    'header': 'Authorization',
    'field': 'image_file',
    'key_env': 'CUTOUT_REMOTE_API_KEY',
    'prefix': 'Bearer ',
}


def env_value(name: str) -> str:
    """Read a key from the environment, then from the app's api.env file."""
    value = os.environ.get(name, '').strip()
    if value:
        return value
    try:
        from core.user_paths import user_data_dir
        path = Path(user_data_dir()) / 'api.env'
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, raw = line.split('=', 1)
            if key.strip() == name:
                return raw.strip().strip('"').strip("'")
    except OSError:
        pass
    return ''


def resolve(config: dict | None) -> dict | None:
    """Normalize user config into a request spec; None when no key is available."""
    config = config or {}
    provider = (config.get('provider') or '').strip() or 'removebg'
    spec = dict(PRESETS.get(provider) or CUSTOM_DEFAULTS)
    spec['provider'] = provider
    for key in ('url', 'header', 'field', 'key_env', 'prefix', 'label'):
        if config.get(key):
            spec[key] = config[key]
    spec.setdefault('prefix', '')
    spec['data'] = {**(spec.get('data') or {}), **(config.get('data') or {})}
    if provider == 'custom' and config.get('headers'):
        spec['headers'] = dict(config['headers'])
    spec['api_key'] = (config.get('api_key') or '').strip() or env_value(spec.get('key_env') or '')
    if not spec.get('url') or not spec['api_key']:
        return None
    return spec


def run(image_bytes: bytes, config: dict | None = None, timeout: float = 90) -> tuple[bytes, str]:
    """Send the image out and return (png_bytes, provider_label)."""
    spec = resolve(config)
    if not spec:
        raise RuntimeError('云端抠图未配置密钥（在 api.env 写入 REMOVE_BG_API_KEY / PHOTOROOM_API_KEY）')
    headers = dict(spec.get('headers') or {})
    if not headers:
        headers[spec['header']] = (spec.get('prefix') or '') + spec['api_key']
    files = {spec['field']: ('cutout.png', image_bytes, 'image/png')}
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(spec['url'], headers=headers, files=files, data=spec.get('data') or {})
    if response.is_error:
        detail = response.text[:300].replace('\n', ' ')
        raise RuntimeError(f'{spec.get("label", spec["provider"])} 返回 {response.status_code}：{detail}')
    content_type = response.headers.get('content-type', '')
    if content_type.startswith('image/'):
        payload = response.content
    else:
        # Some gateways answer with {"image": "<base64>"} or {"data":{"url": ...}}.
        try:
            body = response.json()
        except ValueError as exc:
            raise RuntimeError('云端抠图返回了无法识别的响应') from exc
        encoded = body.get('image') or body.get('image_base64') or (body.get('data') or {}).get('image')
        if isinstance(encoded, str) and encoded:
            payload = base64.b64decode(encoded.split(',')[-1])
        else:
            url = body.get('url') or (body.get('data') or {}).get('url')
            if not isinstance(url, str) or not url:
                raise RuntimeError('云端抠图响应里没有图片')
            payload = httpx.get(url, timeout=timeout, trust_env=False).content
    from PIL import Image
    with Image.open(io.BytesIO(payload)) as image:
        buffer = io.BytesIO()
        image.convert('RGBA').save(buffer, 'PNG', optimize=True)
    return buffer.getvalue(), spec.get('label') or spec['provider']
