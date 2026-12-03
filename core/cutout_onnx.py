"""Local matting via onnxruntime: works with ComfyUI offline, no extra pip package.

Pre/post-processing mirrors the upstream rembg sessions so the ONNX weights behave
the same as their ComfyUI equivalents. Model files are optional downloads; run
`python tools/fetch_cutout_onnx.py --model birefnet-general-lite` once.
"""
from __future__ import annotations

import io
import os
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MODELS = {
    'birefnet-general-lite': {
        'label': 'BiRefNet Lite（本地推荐）',
        'file': 'BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx',
        'url': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx',
        'md5': '4fab47adc4ff364be1713e97b7e66334',
        'size': 1024, 'mean': (0.485, 0.456, 0.406), 'std': (0.229, 0.224, 0.225), 'sigmoid': True,
        'hint': '人物 / 商品 / 通用，质量接近 BiRefNet general，体积小很多',
    },
    'isnet-general-use': {
        'label': 'IS-Net 通用（轻量）',
        'file': 'isnet-general-use.onnx',
        'url': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx',
        'md5': 'fc16ebd8b0c10d971d3513d564d01e29',
        'size': 1024, 'mean': (0.5, 0.5, 0.5), 'std': (1.0, 1.0, 1.0), 'sigmoid': False,
        'hint': '体积最小、速度最快，复杂背景边缘略软',
    },
    'birefnet-general': {
        'label': 'BiRefNet 通用（高质量）',
        'file': 'BiRefNet-general-epoch_244.onnx',
        'url': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx',
        'md5': '7a35a0141cbbc80de11d9c9a28f52697',
        'size': 1024, 'mean': (0.485, 0.456, 0.406), 'std': (0.229, 0.224, 0.225), 'sigmoid': True,
        'hint': '质量最好，约 900 MB，首次加载慢',
    },
    'u2net': {
        'label': 'U2Net（老牌兜底）',
        'file': 'u2net.onnx',
        'url': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx',
        'md5': '60024c5c889badc19c04ad937298a77b',
        'size': 320, 'mean': (0.485, 0.456, 0.406), 'std': (0.229, 0.224, 0.225), 'sigmoid': False,
        'hint': '最省资源，边缘较糊，只做应急',
    },
}
MAX_SIDE = 2560  # inference is fixed-size; cap the composite resolution for speed

_sessions: dict[str, object] = {}
_lock = threading.Lock()


class ModelMissing(RuntimeError):
    """Raised when the ONNX weights were never downloaded."""


def models_dir() -> Path:
    from core.user_paths import user_data_dir
    path = Path(user_data_dir()) / 'models' / 'cutout'
    return path


def model_path(name: str) -> Path:
    return models_dir() / MODELS[name]['file']


def installed() -> dict[str, bool]:
    return {name: model_path(name).is_file() for name in MODELS}


def describe() -> list[dict]:
    return [{'id': name, 'label': spec['label'], 'hint': spec['hint'],
             'ready': model_path(name).is_file(),
             'size_mb': round(model_path(name).stat().st_size / 1048576, 1) if model_path(name).is_file() else None}
            for name, spec in MODELS.items()]


def default_model() -> str:
    """Prefer the smallest good model that is actually on disk."""
    for name in ('birefnet-general-lite', 'isnet-general-use', 'birefnet-general', 'u2net'):
        if model_path(name).is_file():
            return name
    return 'birefnet-general-lite'


def _session(name: str):
    if name not in MODELS:
        raise KeyError(name)
    cached = _sessions.get(name)
    if cached is not None:
        return cached
    path = model_path(name)
    if not path.is_file():
        raise ModelMissing(f'{MODELS[name]["label"]} 未下载，请先运行 tools/fetch_cutout_onnx.py')
    import onnxruntime as ort
    with _lock:
        cached = _sessions.get(name)
        if cached is not None:
            return cached
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 4)))
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        _sessions[name] = ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])
        return _sessions[name]


def _mask(session, spec: dict, image: Image.Image) -> Image.Image:
    """Exact rembg normalization: scale by max, per-channel mean/std, CHW batch."""
    side = spec['size']
    resized = image.convert('RGB').resize((side, side), Image.Resampling.LANCZOS)
    array = np.asarray(resized).astype(np.float32)
    array = array / max(float(array.max()), 1e-6)
    batch = np.empty((1, 3, side, side), dtype=np.float32)
    for channel in range(3):
        batch[0, channel] = (array[:, :, channel] - spec['mean'][channel]) / spec['std'][channel]
    output = session.run(None, {session.get_inputs()[0].name: batch})[0]
    pred = output[:, 0, :, :]
    if spec['sigmoid']:
        pred = 1.0 / (1.0 + np.exp(-pred))
    pred = np.squeeze(pred).astype(np.float32)
    low, high = float(pred.min()), float(pred.max())
    pred = (pred - low) / max(high - low, 1e-6)
    pred = np.clip(pred, 0.0, 1.0)
    mask = Image.fromarray((pred * 255).astype('uint8'), mode='L')
    return mask.resize(image.size, Image.Resampling.LANCZOS)


def run(image_bytes: bytes, model: str = '') -> tuple[bytes, str]:
    """Cut out one image. Returns (png_bytes, model_name)."""
    name = model if model in MODELS else default_model()
    with Image.open(io.BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source)
        original_alpha = image.convert('RGBA').getchannel('A')
        image = image.convert('RGB')
        if max(image.size) > MAX_SIDE:
            ratio = MAX_SIDE / max(image.size)
            image = image.resize((max(1, round(image.width * ratio)), max(1, round(image.height * ratio))), Image.Resampling.LANCZOS)
        mask = _mask(_session(name), MODELS[name], image)
        if original_alpha.getextrema()[0] < 250:
            original_alpha = original_alpha.resize(image.size, Image.Resampling.LANCZOS)
            mask = Image.fromarray(np.minimum(np.asarray(mask), np.asarray(original_alpha)).astype('uint8'), mode='L')
        result = image.convert('RGBA')
        result.putalpha(mask)
    buffer = io.BytesIO()
    result.save(buffer, 'PNG', optimize=True)
    return buffer.getvalue(), name
