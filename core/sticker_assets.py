"""贴纸立绘的素材后处理：去纯色底 → 透明 PNG（裁到内容边界）。

给 image_gen 出来的白底/深灰底立绘用，做成能直接贴到卡片底色上的 PNG。
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image


def strip_background(img: Image.Image, tol: int = 24) -> Image.Image:
    arr = np.array(img.convert("RGBA"))
    h, w = arr.shape[:2]
    rgb = arr[:, :, :3].astype(int)
    corners = np.concatenate([
        rgb[0:6, 0:6].reshape(-1, 3), rgb[0:6, -6:].reshape(-1, 3),
        rgb[-6:, 0:6].reshape(-1, 3), rgb[-6:, -6:].reshape(-1, 3),
    ])
    bg = np.median(corners, axis=0)
    close = np.abs(rgb - bg).max(axis=2) <= tol

    seen = np.zeros((h, w), dtype=bool)
    q = deque()
    border = [(0, x) for x in range(w)] + [(h - 1, x) for x in range(w)] + \
             [(y, 0) for y in range(h)] + [(y, w - 1) for y in range(h)]
    for y, x in border:
        if close[y, x] and not seen[y, x]:
            seen[y, x] = True
            q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and close[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                q.append((ny, nx))

    out = arr.copy()
    out[seen] = (0, 0, 0, 0)
    return Image.fromarray(out, "RGBA")


def prepare(src: str | Path, dst: str | Path, tol: int = 24, pad: int = 8) -> dict:
    img = strip_background(Image.open(src), tol)
    box = img.getbbox()
    if box:
        x0, y0, x1, y1 = box
        img = img.crop((max(0, x0 - pad), max(0, y0 - pad),
                        min(img.width, x1 + pad), min(img.height, y1 + pad)))
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    img.save(dst)
    return {"dst": str(dst), "size": img.size}
