"""PNG 立绘 → 像素精灵 SVG。

1) 去背景（从边缘 flood fill，只吃外围纯色）
2) 裁到内容边界，按 48×56 画布等比缩放
3) 面积平均下采样到像素网格 → 16~24 色中位切分量化（关抖动）
4) 横向同色合并输出 <rect>，可选 8 倍预览 PNG

用法：
  python tools/pixelize.py in.png out.svg --grid 48x56 --colors 18 --preview out_preview.png
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image


def load(src: str) -> Image.Image:
    if src.startswith("http"):
        tmp = Path(".tmp_download.png")
        urllib.request.urlretrieve(src, tmp)
        return Image.open(tmp).convert("RGBA")
    return Image.open(src).convert("RGBA")


def strip_background(img: Image.Image, tol: int = 26) -> Image.Image:
    """从四边 flood fill 去纯色底，不碰角色内部的同色像素。"""
    arr = np.array(img)
    h, w = arr.shape[:2]
    rgb = arr[:, :, :3].astype(int)

    # 用四角中位数当背景色
    corners = np.concatenate([rgb[0:6, 0:6].reshape(-1, 3), rgb[0:6, -6:].reshape(-1, 3),
                              rgb[-6:, 0:6].reshape(-1, 3), rgb[-6:, -6:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)

    close = (np.abs(rgb - bg).max(axis=2) <= tol)
    seen = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if close[y, x] and not seen[y, x]:
                seen[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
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


def to_grid(img: Image.Image, gw: int, gh: int, pad: int = 2) -> Image.Image:
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    inner_w, inner_h = gw - pad * 2, gh - pad * 2
    scale = min(inner_w / img.width, inner_h / img.height)
    nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    small = img.resize((nw, nh), Image.LANCZOS)      # 先按比例缩小
    grid = small.resize((nw, nh), Image.LANCZOS)     # 保持
    return grid, (gw, gh)


def quantize(grid: Image.Image, colors: int) -> Image.Image:
    alpha = grid.split()[3]
    rgb = grid.convert("RGB")
    q = rgb.quantize(colors=colors, method=Image.MEDIANCUT, dither=Image.Dither.NONE)
    q = q.convert("RGBA")
    q.putalpha(alpha.point(lambda a: 255 if a > 110 else 0))
    return q


def to_svg(px: Image.Image, cell: int = 1) -> tuple[str, list[str]]:
    w, h = px.size
    arr = np.array(px)
    palette = sorted({tuple(int(v) for v in arr[y, x])
                      for y in range(h) for x in range(w) if arr[y, x][3] > 0})
    idx = {c: i for i, c in enumerate(palette)}
    rects, hexes = [], []
    for y in range(h):
        x = 0
        while x < w:
            r, g, b, a = arr[y, x]
            if a == 0:
                x += 1
                continue
            x2 = x
            while x2 + 1 < w and tuple(int(v) for v in arr[y, x2 + 1]) == (r, g, b, a):
                x2 += 1
            rects.append((x, y, x2 - x + 1, "#%02x%02x%02x" % (r, g, b)))
            x = x2 + 1
    body = "\n".join(
        '<rect x="%d" y="%d" width="%d" height="1" fill="%s"/>' % rc for rc in rects
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w * cell} {h * cell}" '
        f'width="{w * cell}" height="{h * cell}" shape-rendering="crispEdges">\n{body}\n</svg>'
    )
    hexes = ["#%02x%02x%02x" % c[:3] for c in palette]
    return svg, hexes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("svg")
    ap.add_argument("--grid", default="48x56")
    ap.add_argument("--colors", type=int, default=18)
    ap.add_argument("--preview", default="")
    args = ap.parse_args()

    gw, gh = (int(v) for v in args.grid.lower().split("x"))
    img = load(args.src)
    img = strip_background(img)

    # 等比缩放进画布，居中
    bbox = img.getbbox()
    content = img.crop(bbox)
    scale = min((gw - 4) / content.width, (gh - 4) / content.height)
    nw, nh = max(1, round(content.width * scale)), max(1, round(content.height * scale))
    canvas = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    canvas.paste(content.resize((nw, nh), Image.LANCZOS),
                 ((gw - nw) // 2, (gh - nh) // 2))

    px = quantize(canvas, args.colors)
    svg, hexes = to_svg(px)
    Path(args.svg).write_text(svg, encoding="utf-8")

    if args.preview:
        big = px.resize((gw * 8, gh * 8), Image.NEAREST)
        flat = Image.new("RGBA", big.size, (26, 27, 32, 255))
        flat.alpha_composite(big)
        flat.convert("RGB").save(args.preview)

    print(json.dumps({"svg": args.svg, "colors": len(hexes), "palette": hexes,
                      "rects": svg.count("<rect")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
