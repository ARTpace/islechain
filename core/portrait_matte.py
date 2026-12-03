"""立绘去底（抠图）：把「纯色底」立绘变成干净的透明 PNG。

做过两件事，分别对应两类问题：

    cutout_background()  新图：从原图整张抠，去掉与画布边缘连通的外围底色
    remove_residue()     旧图：已经抠过但内部还留着底色碎块（发丝空隙、
                         手臂与身体之间的缝）的，把那些「又白又薄、被深色
                         包着」的小块清掉，同时不碰牙齿、眼白、高光、白袜

判定残留块的条件（同时满足）：
    * 颜色接近白底（三通道都亮、饱和度低）
    * 很薄（最厚 ≤ 8px）或很小（≤ 6000px）
    * 周围一圈以深色为主（发丝/描边），或紧贴透明区
这样牙齿（周围是皮肤）、眼白（周围是脸）不会被误删。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

BG_BRIGHT = 230          # 白底判定：最暗通道
BG_CHROMA = 26           # 白底判定：通道最大差
MAX_THICK = 8.5          # 残留块最厚（像素）
MAX_AREA = 6000          # 残留块最大面积（像素）
DARK_LUMA = 115          # 判定「深色包围」的亮度阈值
DARK_RATIO = 0.5         # 深色包围占比阈值
MIN_FREE_AREA = 150      # 小于这个面积、又不在透明边附近的，当成眼睛高光放过


def _label_candidates(arr):
    rgb = arr[..., :3].astype(np.int16)
    alpha = arr[..., 3]
    bright = (rgb.min(2) >= BG_BRIGHT) & ((rgb.max(2) - rgb.min(2)) <= BG_CHROMA)
    candidate = (alpha > 16) & bright
    labels, count = ndimage.label(candidate)
    return candidate, labels, count


def remove_residue(image: Image.Image) -> Image.Image:
    """清掉已抠图立绘内部残留的背景色碎块。"""
    arr = np.array(image.convert("RGBA"))
    candidate, labels, count = _label_candidates(arr)
    if not count:
        return image
    alpha = arr[..., 3]
    thickness = ndimage.distance_transform_edt(candidate)
    luma = arr[..., :3].astype(np.int16).mean(2)
    near_edge = ndimage.binary_dilation(alpha == 0, np.ones((9, 9), bool))
    blocks = ndimage.find_objects(labels)
    kill = np.zeros_like(candidate)
    for index in range(1, count + 1):
        box = blocks[index - 1]
        comp = labels[box] == index
        area = int(comp.sum())
        if area < 12 or area > MAX_AREA:
            continue
        if float(thickness[box][comp].max()) > MAX_THICK:
            continue
        whole = labels == index
        touches_edge = bool((near_edge & whole).any())
        if area < MIN_FREE_AREA and not touches_edge:
            continue
        total = int(whole.sum())
        pixels = arr[..., :3][whole].astype(np.int16)
        # 底色是「一整块平涂」，白衣服/白袜有明暗过渡：用内部方差区分
        if float(pixels.std(axis=0).max()) > 5.5 or int(pixels.mean()) < 242:
            continue
        ring = ndimage.binary_dilation(whole, np.ones((7, 7), bool)) & ~whole
        if not touches_edge and float((luma[ring] < DARK_LUMA).mean()) < DARK_RATIO:
            continue
        kill |= whole
    if not kill.any():
        return image
    arr[..., 3] = np.where(kill, 0, alpha)
    return Image.fromarray(arr)


def _defringe(arr):
    """把边缘半透明像素的 RGB 换成最近实心颜色，避免半透明处泛出底色。"""
    solid = arr[..., 3] >= 250
    if not solid.any():
        return arr
    edge = (arr[..., 3] > 0) & ~solid
    if edge.any():
        nearest = ndimage.distance_transform_edt(~solid, return_distances=False,
                                                 return_indices=True)
        arr[edge, :3] = arr[nearest[0][edge], nearest[1][edge], :3]
    return arr


def cutout_background(source: Path | str, target: Path | str) -> Path:
    """把纯色底立绘抠成透明 PNG，写到 target。"""
    with Image.open(source) as opened:
        arr = np.array(opened.convert("RGBA"))

    rgb = arr[..., :3].astype(np.int16)
    ring = np.concatenate([
        rgb[:8].reshape(-1, 3), rgb[-8:].reshape(-1, 3),
        rgb[:, :8].reshape(-1, 3), rgb[:, -8:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    spread = float(np.percentile(np.abs(ring - bg).max(axis=1), 90))
    tolerance = float(np.clip(spread + 14, 16, 46))
    close = np.abs(rgb - bg).max(axis=2) <= tolerance

    labels, _ = ndimage.label(close)
    border = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    outside = {int(v) for v in border if v}
    exterior = np.isin(labels, list(outside)) if outside else np.zeros_like(close)

    alpha = np.where(exterior, 0, 255).astype(np.uint8)
    arr[..., 3] = alpha

    # 边缘 1px 软化 + 反预乘，去掉镶在轮廓上的白边
    soft = ndimage.gaussian_filter(alpha.astype(np.float32), 0.45)
    soft[exterior] = 0
    soft[alpha == 255] = 255
    arr[..., 3] = np.clip(soft, 0, 255).astype(np.uint8)
    a = arr[..., 3].astype(np.float32)[..., None] / 255.0
    blended = (arr[..., :3].astype(np.float32) - (1 - a) * bg) / np.maximum(a, 0.08)
    arr[..., :3] = np.where(a > 0.02, np.clip(blended, 0, 255), arr[..., :3]).astype(np.uint8)

    image = remove_residue(Image.fromarray(arr))
    arr = _defringe(np.array(image))
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr).save(target, "PNG", optimize=True)
    return target


def refine_file(path: Path | str) -> bool:
    """原地清理一张已落盘立绘的残留底色；真的改了才写回，返回是否改动。"""
    path = Path(path)
    with Image.open(path) as opened:
        original = opened.convert("RGBA")
    cleaned = remove_residue(original)
    if cleaned is original:
        return False
    before = np.array(original)
    after = np.array(cleaned)
    if np.array_equal(before, after):
        return False
    cleaned.save(path, "PNG", optimize=True)
    return True
