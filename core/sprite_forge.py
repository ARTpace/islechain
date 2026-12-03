"""定稿立绘 → 动作视频 → 抽帧 → 抠像 → 基线对齐 → 精灵图集。

只做确定性像素处理，不调模型、不写历史、不碰存储：
- 抽帧/取时长交给 ffmpeg（与 routers/media_ops.py 同一种调法）
- 抠像只用 numpy + PIL：不引入 scipy（本机环境没有 scipy，
  也不好在抠像这种边缘步骤上押一个可选依赖）
- 基线对齐复用 core.sprite_frame 的同一套画布口径（脚底 92%、水平居中）

上游设计参考 agent-sprite-forge：每个动作一条视频，抽帧后过质检，
不通过就把指标原样抛给界面，让人决定重跑而不是悄悄放过。
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

# 画布档位：与界面一致，宽高都在这里校验，路由不再重复
CANVAS_PRESETS = ((128, 192), (256, 384), (384, 576))
BASELINE = 0.92
CENTER = 0.5
CONTENT_RATIO = 0.88      # 角色内容占画布高度的比例（留出头顶与脚下）
FRAME_MIN, FRAME_MAX = 4, 24
FPS_MIN, FPS_MAX = 6, 30

# 质检阈值：超过就判「需要重拍」，数值与被判定项一起回给界面
FEET_DRIFT_MAX = 0.03
CENTER_DRIFT_MAX = 0.02
SCALE_DRIFT_MAX = 0.05

ACTION_CATALOG: tuple[dict, ...] = (
    {"id": "idle", "label": "待机", "loop": True,
     "prompt": "角色保持站立待机，轻微呼吸起伏，双脚不离地，身体不位移"},
    {"id": "walk", "label": "行走", "loop": True,
     "prompt": "角色原地行走，手脚交替摆动，步幅均匀，身体不前后位移"},
    {"id": "run", "label": "奔跑", "loop": True,
     "prompt": "角色原地奔跑，手肘弯曲前后摆臂，身体前倾，双脚交替离地"},
    {"id": "attack", "label": "攻击", "loop": False,
     "prompt": "角色原地挥出一次攻击，起手蓄力后快速挥击，最后回到站姿"},
    {"id": "jump", "label": "跳跃", "loop": False,
     "prompt": "角色原地起跳，屈膝后跳起，空中收腿，落地回到站姿"},
    {"id": "hurt", "label": "受击", "loop": False,
     "prompt": "角色受到冲击向后仰身，略微晃动后恢复站姿"},
)

_ACTION_BY_ID = {item["id"]: item for item in ACTION_CATALOG}

# 朝向：精灵集按视角分组。每个朝向必须有自己的定稿立绘（模型不会在视频里自己转身），
# 所以这里只负责提示词措辞与导出命名，视角图由页面按朝向分别提供。
VIEW_CATALOG: tuple[dict, ...] = (
    {"id": "front", "label": "正面", "suffix": "front",
     "prompt": "角色正对镜头站立，双肩与胯部正对画面"},
    {"id": "side", "label": "侧面", "suffix": "side",
     "prompt": "角色保持正侧面 90 度站姿，只露出单侧轮廓，鼻尖与脚尖朝同一方向"},
    {"id": "back", "label": "背面", "suffix": "back",
     "prompt": "角色保持背对镜头的站姿，只看到后脑、后背与后跟"},
)

_VIEW_BY_ID = {item["id"]: item for item in VIEW_CATALOG}


class SpriteForgeError(RuntimeError):
    """可预期的处理失败：消息直接给界面看，不带堆栈细节。"""


# ---------------------------------------------------------------- 动作与规格

def action_catalog() -> list[dict]:
    return [dict(item) for item in ACTION_CATALOG]


def action_info(action_id: str) -> dict:
    info = _ACTION_BY_ID.get(str(action_id or "").strip().lower())
    if not info:
        raise SpriteForgeError(f"未知动作：{action_id}")
    return dict(info)


def view_catalog() -> list[dict]:
    return [dict(item) for item in VIEW_CATALOG]


def view_info(view_id: str) -> dict:
    info = _VIEW_BY_ID.get(str(view_id or "").strip().lower() or "front")
    if not info:
        raise SpriteForgeError(f"未知朝向：{view_id}")
    return dict(info)


def action_prompt(action_id: str, style: str = "", view: str = "front") -> str:
    """把动作描述补成一条图生视频提示词：只描述动作与朝向，不改角色外观。"""
    info = action_info(action_id)
    facing = view_info(view)
    tail = "画面固定机位，纯色背景，角色全身完整入画，不出现场景与文字，保持与原图一致的角色外观与配色"
    text = f"{info['prompt']}。{facing['prompt']}，全程不转身。{tail}。"
    style = (style or "").strip()
    if style:
        text += f" 风格：{style}。"
    return text


def normalize_spec(canvas_w, canvas_h, frame_count, fps) -> dict:
    """校验画布/帧数/帧率，返回收敛后的整数规格。"""
    try:
        cw, ch = int(canvas_w), int(canvas_h)
        count = int(frame_count)
        rate = int(fps)
    except (TypeError, ValueError) as exc:
        raise SpriteForgeError("画布、帧数、帧率必须是整数") from exc
    if (cw, ch) not in CANVAS_PRESETS:
        raise SpriteForgeError("画布只支持 128×192 / 256×384 / 384×576")
    if not FRAME_MIN <= count <= FRAME_MAX:
        raise SpriteForgeError(f"帧数需在 {FRAME_MIN}–{FRAME_MAX} 之间")
    if not FPS_MIN <= rate <= FPS_MAX:
        raise SpriteForgeError(f"帧率需在 {FPS_MIN}–{FPS_MAX} 之间")
    return {"canvas": (cw, ch), "frames": count, "fps": rate}


# ---------------------------------------------------------------- 视频探针与抽帧

def _ffmpeg(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise SpriteForgeError(f"未找到 {name}，无法处理视频")
    return found


def probe_video(path: str | Path) -> dict:
    ffprobe = _ffmpeg("ffprobe")
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height,duration,nb_frames,r_frame_rate",
           "-show_entries", "format=duration", "-of", "json", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise SpriteForgeError((proc.stderr or "无法读取视频信息").strip()[:200])
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise SpriteForgeError("无法解析视频信息") from exc
    stream = (data.get("streams") or [{}])[0]
    duration = _float(stream.get("duration")) or _float((data.get("format") or {}).get("duration"))
    if not duration:
        raise SpriteForgeError("视频没有可用时长，无法定帧")
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "duration": duration,
    }


def _float(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def extract_frames(video: str | Path, out_dir: str | Path, count: int, prefix: str = "frame",
                   fps: float | None = None) -> list[str]:
    """抽出 count 帧，返回按时间排序的本地路径。

    给了 `fps` 就按真实播放速度取「连续 count 帧」（动作幅度最大的那一段），
    这样 8 帧 @12fps 就是 0.67 秒的真实动作，而不是把整段 5 秒抽稀成 8 张再快放。
    没给 fps 才退回整段等距抽样（旧行为，适合只想看整段大概）。
    """
    count = max(FRAME_MIN, int(count))
    info = probe_video(video)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob(f"{prefix}_*.png"):
        stale.unlink(missing_ok=True)

    rate = float(fps) if fps else count / max(0.2, info["duration"])
    pattern = str(out_dir / f"{prefix}_%03d.png")
    cmd = [_ffmpeg("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
           "-i", str(video), "-vsync", "0", "-vf", f"fps={rate:.6f}", pattern]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    produced = sorted(out_dir.glob(f"{prefix}_*.png"))
    if proc.returncode != 0 or not produced:
        raise SpriteForgeError((proc.stderr or "视频抽帧失败").strip()[:200])

    picked = _motion_window([str(p) for p in produced], count) if fps else _spread(produced, count)
    keep = {Path(p) for p in picked}
    for path in produced:
        if path not in keep:
            path.unlink(missing_ok=True)
    return [str(path) for path in picked]


def _spread(items: Sequence, count: int) -> list:
    """在 items 里等距取 count 个；不足时原样返回。"""
    if len(items) <= count:
        return list(items)
    step = (len(items) - 1) / (count - 1) if count > 1 else 0
    return [items[min(len(items) - 1, int(round(i * step)))] for i in range(count)]


def _motion_window(paths: Sequence[str], count: int) -> list:
    """在整段视频的帧里挑出「连续 count 帧、动作量最大」的窗口。

    原来按整段等距抽帧，5 秒视频抽 8 张 = 每帧跨 0.65 秒，
    播起来就是动作被抽稀后快进，看着既不连续也不像真实节奏。
    连续窗口才是真速度；挑动作量最大的那段，避免拿到几乎静止的头尾。
    """
    if len(paths) <= count:
        return list(paths)
    thumbs = []
    for path in paths:
        with Image.open(path) as handle:
            thumbs.append(np.asarray(handle.convert("L").resize((48, 64)), dtype=np.float32))
    diffs = np.array([float(np.abs(thumbs[i + 1] - thumbs[i]).mean()) for i in range(len(thumbs) - 1)])
    if count <= 1:
        return [paths[int(diffs.argmax())]] if len(diffs) else list(paths[:count])
    scores = [diffs[i:i + count - 1].sum() for i in range(len(diffs) - count + 2)]
    start = int(np.argmax(scores)) if scores else 0
    return list(paths[start:start + count])


# ---------------------------------------------------------------- 抠像

def background_color(img: Image.Image) -> tuple[int, int, int]:
    """取四边像素的中位数当背景色：比取角落更抗噪点和水印。"""
    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    edge = max(2, min(h, w) // 64)
    samples = np.concatenate([
        arr[:edge].reshape(-1, 3), arr[-edge:].reshape(-1, 3),
        arr[:, :edge].reshape(-1, 3), arr[:, -edge:].reshape(-1, 3),
    ], axis=0)
    median = np.median(samples, axis=0)
    return tuple(int(v) for v in median)


def _flood_from_border(background_like: Image.Image) -> Image.Image:
    """从画面四边向内扩散，返回与边缘连通的背景区域（0/255 蒙版）。

    先在缩略图上做四邻域生长，再把结果放大回全尺寸，与全尺寸的
    「像背景」蒙版取交 —— 纯 numpy 实现，不引入 scipy；缩略图上几十次
    迭代就能铺满，全尺寸只做一次交运算，720×1280 也在几十毫秒内。
    """
    w, h = background_like.size
    factor = max(1, min(w, h) // 160)
    small = background_like.resize((max(1, w // factor), max(1, h // factor)), Image.NEAREST)
    like = np.asarray(small) > 127
    filled = np.zeros_like(like)
    filled[0, :] = like[0, :]
    filled[-1, :] |= like[-1, :]
    filled[:, 0] |= like[:, 0]
    filled[:, -1] |= like[:, -1]
    while True:
        grown = filled.copy()
        grown[1:, :] |= filled[:-1, :] & like[1:, :]
        grown[:-1, :] |= filled[1:, :] & like[:-1, :]
        grown[:, 1:] |= filled[:, :-1] & like[:, 1:]
        grown[:, :-1] |= filled[:, 1:] & like[:, :-1]
        if grown.sum() == filled.sum():
            break
        filled = grown

    reach = Image.fromarray((filled * 255).astype(np.uint8), "L").resize((w, h), Image.NEAREST)
    full = np.where((np.asarray(reach) > 0) & (np.asarray(background_like) > 127), 255, 0).astype(np.uint8)
    return Image.fromarray(full, "L")


def clean_alpha(img: Image.Image, alpha: Image.Image, hole_ratio: float = 0.0004,
                min_island: int = 24) -> Image.Image:
    """收尾清理：掉外部碎点、补内部小洞，并把洞里的底色填成周围颜色。

    浅色头发是最坏的输入：发丝和灰底只差十几个色阶，抠出来会带两种毛病 ——
    外部飘着几颗孤立碎点，头发里被连通判定打穿成小洞。碎点按连通块大小丢掉；
    洞只在「不碰画面边缘、面积够小」时补，避免把手臂和躯干之间的镂空一起填死。
    """
    from scipy import ndimage

    rgb = np.asarray(img.convert("RGB")).astype(np.uint8)
    mask = np.asarray(alpha) >= 128
    height, width = mask.shape

    labeled, count = ndimage.label(mask)
    if count:
        sizes = ndimage.sum(mask, labeled, range(1, count + 1))
        keep = np.zeros(count + 1, dtype=bool)
        keep[1:] = sizes >= min_island
        mask = keep[labeled]

    holes = np.zeros_like(mask)
    labeled_bg, count_bg = ndimage.label(~mask)
    if count_bg:
        border_ids = set(np.unique(np.concatenate(
            [labeled_bg[0], labeled_bg[-1], labeled_bg[:, 0], labeled_bg[:, -1]])))
        sizes_bg = ndimage.sum(~mask, labeled_bg, range(1, count_bg + 1))
        # 只补很小的洞（发丝间的空洞通常几十像素）。腿之间那种大镂空是真实背景，
        # 补上会变成一条白杠，必须留透。
        limit = max(48.0, hole_ratio * width * height)
        for idx in range(1, count_bg + 1):
            if idx in border_ids or sizes_bg[idx - 1] > limit:
                continue
            holes |= labeled_bg == idx
    if holes.any():
        filled = rgb.astype(np.float32)
        for _ in range(6):
            blurred = ndimage.gaussian_filter(filled, (2.0, 2.0, 0))
            filled[holes] = blurred[holes]
        rgb = np.clip(filled, 0, 255).astype(np.uint8)
        mask = mask | holes

    out = Image.fromarray(rgb, "RGB").convert("RGBA")
    out.putalpha(Image.fromarray(np.where(mask, 255, 0).astype(np.uint8), "L"))
    return out


def cut_out(img: Image.Image, tolerance: int = 26, softness: float = 1.0,
            clean: bool = True) -> Image.Image:
    """纯色底抠像：只吃掉与画面边缘连通的背景，角色内部同色区域不会被穿孔。

    `tolerance` 是通道最大差值容差，背景有轻微渐变时可以调大；
    非纯色背景（场景图）不在这个函数的处理范围，结果会明显变差。
    """
    rgba = img.convert("RGBA")
    if rgba.getextrema()[3][0] < 250:
        return rgba  # 已经是透明图，不重复处理

    tolerance = max(4, min(120, int(tolerance)))
    # 判「能不能走过去」用宽松容差：视频压缩在纯色底上会留一圈振铃，
    # 按严格容差会形成闭环，背景只掉外面一层。真正的取舍在下面两张网里做。
    fill_tolerance = min(120, max(tolerance, round(tolerance * 2.4)))
    rgba_rgb = np.asarray(rgba.convert("RGB")).astype(np.int16)
    bg = np.array(background_color(rgba), dtype=np.int16)
    dist = np.abs(rgba_rgb - bg).max(axis=2)
    strict = dist <= tolerance
    lenient = Image.fromarray(((dist <= fill_tolerance) * 255).astype(np.uint8), "L")

    reach = np.asarray(_flood_from_border(lenient)) > 127
    foreground = Image.fromarray(np.where(reach, 0, 255).astype(np.uint8), "L")
    # 前景「厚」的部分要留住：贴近背景色的深色部件（靴子、披风内侧）常被误判成背景，
    # 但它们是有宽度的实心区域；只有贴边界 2px 的薄边才当压缩振铃一起吃掉。
    thick = np.asarray(foreground.filter(ImageFilter.MinFilter(5))) > 127
    thin = (np.asarray(foreground) > 127) & ~thick

    remove = reach & (strict | thin)
    alpha = np.where(remove, 0, 255).astype(np.uint8)
    alpha_img = Image.fromarray(alpha, "L")
    if clean:
        cleaned = clean_alpha(rgba, alpha_img)
        alpha_img = cleaned.split()[3]
    else:
        cleaned = rgba.copy()
    # 先收 1px 去掉背景残留的描边，再轻微模糊出软边
    alpha_img = alpha_img.filter(ImageFilter.MinFilter(3))
    if softness > 0:
        alpha_img = alpha_img.filter(ImageFilter.GaussianBlur(max(0.3, float(softness))))

    rgb = np.asarray(cleaned.convert("RGB")).astype(np.float32)
    cover = np.asarray(alpha_img).astype(np.float32) / 255.0
    bg_arr = np.array(background_color(rgba), dtype=np.float32)
    # 边缘半透明像素是「角色 × 底色」的混合，带底色会显出一圈灰白晕；
    # 按 alpha 反解出角色本色（observed = a*fg + (1-a)*bg），边缘才不发灰。
    # 只处理覆盖度够高的像素：alpha 很低的边缘几乎是纯底色，反解会把噪声放大成白边。
    edge = (cover > 0.35) & (cover < 0.96)
    if edge.any():
        ratio = np.maximum(cover, 0.35)[..., None]
        solved = bg_arr + (rgb - bg_arr) / ratio
        rgb = np.where(edge[..., None], np.clip(solved, 0, 255), rgb)
    # 贴着轮廓、又几乎和底色一样的像素才是灰白晕；角色内部的浅色发丝是实心内容，不能削
    solid = cover >= 0.5
    inner = np.asarray(Image.fromarray((solid * 255).astype(np.uint8), "L")
                       .filter(ImageFilter.MinFilter(5))) > 127
    near_bg = np.abs(rgb - bg_arr).max(axis=2) <= 10
    cover = np.where(near_bg & ~inner & (cover < 0.97), cover * 0.25, cover)
    alpha_img = Image.fromarray((np.clip(cover, 0, 1) * 255).astype(np.uint8), "L")

    out = Image.fromarray(rgb.astype(np.uint8), "RGB").convert("RGBA")
    out.putalpha(alpha_img)
    # 模糊会在边缘留下几乎看不见的低 alpha 残渣（几个像素就能把 bbox 撑大，连带毁掉缩放基准）
    low = np.asarray(out.split()[3])
    low = np.where(low < 16, 0, low).astype(np.uint8)
    # 画面最外一圈必然是背景：视频压缩会在边框留几个半透明点，清掉免得污染 bbox
    ring = max(1, min(low.shape) // 200)
    low[:ring, :] = 0
    low[-ring:, :] = 0
    low[:, :ring] = 0
    low[:, -ring:] = 0
    # 背景里偶尔有压缩残留的深色小点，会被当成前景活下来（几个像素就能把 bbox 拉偏）
    from scipy import ndimage

    labeled, count = ndimage.label(low >= 16)
    if count > 1:
        sizes = ndimage.sum(low >= 16, labeled, range(1, count + 1))
        tiny = [i for i in range(1, count + 1) if sizes[i - 1] < 48]
        if tiny:
            low = np.where(np.isin(labeled, tiny), 0, low).astype(np.uint8)

    # 被四肢围住、从画面边缘扩不进来的那块背景（最典型就是两腿之间）。
    # 这类区域颜色接近底色、整块平均色也接近底色；头发虽然发白，但整块平均色离底色远得多。
    # 判据用「整块平均色差」而不是单像素，才不会再啃掉发丝。
    wide = dist <= tolerance * 3
    blobs, blob_count = ndimage.label(wide)
    if blob_count:
        areas = ndimage.sum(wide, blobs, range(1, blob_count + 1))
        means = ndimage.mean(dist, blobs, range(1, blob_count + 1))
        touches = set(np.unique(np.concatenate(
            [blobs[0], blobs[-1], blobs[:, 0], blobs[:, -1]])))
        holes = [i for i in range(1, blob_count + 1)
                 if i not in touches and areas[i - 1] >= 200 and means[i - 1] <= tolerance * 1.6]
        if holes:
            low = np.where(np.isin(blobs, holes), 0, low).astype(np.uint8)
    out.putalpha(Image.fromarray(low, "L"))
    return out


def clean_corner(img: Image.Image, right: float = 0.14, bottom: float = 0.11) -> Image.Image:
    """抹掉视频生成水印（固定落在右下角）。

    水印是近白细字，抠像判不准颜色，会留下碎点；对齐时角色被压在中央 88% 区域内，
    右下角这一小块不会碰到身体，直接填背景色最省事。
    """
    out = img.copy()
    w, h = out.size
    box = (int(w * (1 - right)), int(h * (1 - bottom)), w, h)
    fill = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), background_color(img) + (255,))
    out.paste(fill, box)
    return out


def matte_frame(path: str | Path, tolerance: int = 26) -> Image.Image:
    with Image.open(path) as handle:
        handle.load()
        return cut_out(clean_corner(handle), tolerance=tolerance)


def auto_tolerance(img: Image.Image, candidates: Sequence[int] = (8, 12, 16, 20, 26, 34)) -> int:
    """按「边缘必须抠干净、角色尽量不丢」自动挑容差。

    浅灰底 + 银白头发是最坏的一类：头发和背景只差十几个色阶，
    固定容差 26 会把头发整片吃掉（实测只剩描边），固定 12 又会在背景留脏边。
    判据只看画面最外一圈：背景一定在最外圈，哪一档能把它吃到 99% 以上就取最小档，
    其余区域交给 cut_out 的连通/厚度规则，避免为了头发把整张图抠穿。
    """
    rgba = img.convert("RGBA")
    w, h = rgba.size
    ring = max(3, min(w, h) // 100)
    best = max(candidates)
    for tol in candidates:
        alpha = np.asarray(cut_out(rgba, tolerance=tol).split()[3])
        edges = np.concatenate([alpha[:ring].ravel(), alpha[-ring:].ravel(),
                                alpha[:, :ring].ravel(), alpha[:, -ring:].ravel()])
        if edges.size and float((edges == 0).mean()) >= 0.99:
            best = int(tol)
            break
    return best


# ---------------------------------------------------------------- 基线对齐

def drop_specks(im: Image.Image, min_px: int = 40, threshold: int = 24) -> Image.Image:
    """丢掉与主体分离的极小块（缩放重采样会把边缘碎点放大成孤立白点）。

    只按面积删，不碰轮廓：贴身的发丝、手指都和主体连通，不会误删。
    """
    from scipy import ndimage

    alpha = np.asarray(im.split()[3])
    mask = alpha >= threshold
    labeled, count = ndimage.label(mask)
    if count <= 1:
        return im
    sizes = ndimage.sum(mask, labeled, range(1, count + 1))
    keep_biggest = int(np.argmax(sizes)) + 1
    small = [i for i in range(1, count + 1) if i != keep_biggest and sizes[i - 1] < min_px]
    if not small:
        return im
    out_alpha = np.where(np.isin(labeled, small), 0, alpha).astype(np.uint8)
    out = im.copy()
    out.putalpha(Image.fromarray(out_alpha, "L"))
    return out


def solid_bbox(im: Image.Image, threshold: int = 32) -> tuple[int, int, int, int] | None:
    """按「实心像素」算包围盒：边缘半透明残渣不算，否则 bbox 会被几个点拉偏。"""
    solid = np.asarray(im.convert("RGBA").split()[3]) >= threshold
    ys, xs = np.nonzero(solid)
    if not len(xs):
        return None
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def feet_anchor(im: Image.Image) -> tuple[float, float] | None:
    """脚底锚点：最低那一行的横向质心 + 最低行位置。

    按 bbox 居中会把「头发多出来一撮」「手臂张开一点」也当成位移，
    相邻帧就会左右抖；脚是站着不动的，用脚底接触点做锚点稳得多。
    """
    alpha = np.asarray(im.convert("RGBA").split()[3])
    ys, _ = np.nonzero(alpha >= 8)
    if not len(ys):
        return None
    y0, y1 = int(ys.min()), int(ys.max())
    solid = alpha >= 64
    band_top = max(y0, int(y1 - max(2, (y1 - y0) * 0.06)))
    band = np.nonzero(solid[band_top:y1 + 1])[1]
    if not len(band):
        band = np.nonzero(solid[y1:y1 + 1])[1]
    return (float(band.mean()), float(y1))


def align_frames(frames: Sequence[Image.Image], canvas: tuple[int, int],
                 baseline: float = BASELINE, center: float = CENTER,
                 content_ratio: float = CONTENT_RATIO) -> tuple[list[Image.Image], list[dict]]:
    """整套动作共用一个缩放比例：脚底贴基线，脚底中点对画布中线。

    统一比例是关键 —— 每帧各自缩放到固定高度看起来会「呼吸」，
    一组动作必须保持同一像素尺度，身高差异交给素材本身。
    水平位置也只看脚底，不看 bbox 中心，否则发丝/手臂的形变会变成整体抖动。
    """
    if not frames:
        raise SpriteForgeError("没有可对齐的帧")
    boxes = [solid_bbox(im) for im in frames]
    heights = [box[3] - box[1] for box in boxes if box]
    if not heights:
        raise SpriteForgeError("整组帧都是空白，抠像可能把角色一起抠掉了")

    cw, ch = canvas
    target_h = ch * content_ratio
    scale = target_h / max(heights)
    scale = max(0.05, min(4.0, scale))

    out: list[Image.Image] = []
    metrics: list[dict] = []
    for im, box in zip(frames, boxes, strict=False):
        layer = Image.new("RGBA", canvas, (0, 0, 0, 0))
        anchor = feet_anchor(im) if box else None
        if box and anchor:
            feet_x, feet_y = anchor
            left = round(cw * center - feet_x * scale)
            top = round(ch * baseline - feet_y * scale)
            scaled = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                               Image.LANCZOS)
            layer.paste(scaled, (left, top), scaled)
            layer = drop_specks(layer)
        out.append(layer)
        out_box = solid_bbox(layer)
        anchor_out = feet_anchor(layer)
        if not out_box or not anchor_out:
            metrics.append({"feet": 0.0, "center": 0.0, "height": 0.0, "empty": True})
            continue
        metrics.append({
            "feet": round(out_box[3] / ch, 4),
            # 水平这里量的是「脚底锚点落在画布哪」，不是 bbox 中点：
            # 走路时手脚左右摆，bbox 中点每帧都不一样，拿它当漂移会把正常动作判成错位。
            "center": round(anchor_out[0] / cw, 4),
            "height": round((out_box[3] - out_box[1]) / ch, 4),
            "empty": False,
        })
    return out, metrics


# ---------------------------------------------------------------- 转圈截帧（八方向）

# 一条「原地匀速转一圈」的视频就能切出八个朝向：同一段光线、同一套画风，
# 不会像逐方向生图那样每张脸都漂一点。朝向名字按「观察者看到的方位」命名。
DIRECTION_CATALOG: tuple[dict, ...] = (
    {"id": "front", "label": "正面", "deg": 0},
    {"id": "front-right", "label": "右前", "deg": 45},
    {"id": "right", "label": "右侧", "deg": 90},
    {"id": "back-right", "label": "右后", "deg": 135},
    {"id": "back", "label": "背面", "deg": 180},
    {"id": "back-left", "label": "左后", "deg": 225},
    {"id": "left", "label": "左侧", "deg": 270},
    {"id": "front-left", "label": "左前", "deg": 315},
)
TURN_MIN, TURN_MAX = 8, 48


def direction_catalog() -> list[dict]:
    return [dict(item) for item in DIRECTION_CATALOG]


def turn_prompt(style: str = "") -> str:
    """转圈视频的提示词：只描述转身方式，不改外观。"""
    text = ("角色原地匀速转一整圈，完整 360 度回到正面，机位固定不移动，纯色背景。"
            "视线始终水平、只绕竖直轴转身，不要抬头或俯视，双脚原地不移动。"
            "角色全身完整入画，不出现场景、阴影与文字，保持与原图一致的外观与配色。")
    style = (style or "").strip()
    return f"{text} 风格：{style}。" if style else text


def silhouette(frame: Image.Image, size: tuple[int, int] = (32, 48)) -> np.ndarray:
    """把一帧压成剪影网格，用来比较「转到了哪个角度」。

    只有 alpha 参与比较：抠完像颜色与光照已经被剥掉，轮廓是判断朝向最稳的信号。
    先按内容高度统一缩放、水平居中留白，**不**按包围盒拉伸 ——
    正侧最窄、正/背面最宽，这个宽度差本身就是角度信息，拉伸会把它抹平。
    """
    width, height = size
    alpha = frame.convert("RGBA").split()[3]
    box = alpha.getbbox()
    if box:
        alpha = alpha.crop(box)
    scale = height / max(1, alpha.height)
    inner_w = max(1, min(width, int(round(alpha.width * scale))))
    shrunk = alpha.resize((inner_w, height), Image.LANCZOS)
    canvas = Image.new("L", size, 0)
    canvas.paste(shrunk, ((width - inner_w) // 2, 0))
    return np.asarray(canvas, dtype=np.float32) / 255.0


def match_front(frames: Sequence[Image.Image], ref: Image.Image | None = None,
                start: int = 0) -> tuple[int, float]:
    """在候选帧里找「和正面立绘最像」的那一帧。

    没有参考图就退回约定：视频从正面开始，用起始帧当 0 度。
    返回 (帧下标, 与该帧的剪影差)；差值越大说明模型根本没转回正面。
    """
    if not frames:
        raise SpriteForgeError("没有候选帧")
    total = len(frames)
    if ref is None:
        return int(start) % total, 0.0
    target = silhouette(ref)
    scores = [float(np.abs(silhouette(frame) - target).mean()) for frame in frames]
    index = int(np.argmin(scores))
    return index, round(scores[index], 4)


def turn_profile(frames: Sequence[Image.Image], front: int = 0) -> dict:
    """相对正面帧的差异曲线：判断这段视频到底转没转够一圈。

    转满一圈的特征是差异从 0 起、在半圈处到峰值、回落到 0 附近。
    只是轻轻晃动身体的话峰值会低得离谱，直接告诉用户重拍，别硬切。
    """
    total = len(frames)
    if total < 4:
        raise SpriteForgeError("转圈视频至少需要 4 张候选帧")
    target = silhouette(frames[front % total])
    profile = [float(np.abs(silhouette(frame) - target).mean()) for frame in frames]
    sampled = [profile[int(round(i * total / 8)) % total] for i in range(1, 8)]
    peak = max(profile)
    swing = max(sampled) - min(sampled)
    # 阈值来自实测：真的转一圈时峰值 0.15–0.45、摆动 0.1 以上；
    # 站着轻微晃动的素材峰值不到 0.05，两者不重叠。
    return {
        "profile": [round(value, 4) for value in profile],
        "peak": round(peak, 4),
        "swing": round(swing, 4),
        "turned": bool(peak >= 0.08 and swing >= 0.05),
    }


def cut_directions(frames: Sequence[Image.Image], start: int = 0, direction: int = 1,
                   count: int = 8, period: int | None = None) -> tuple[list[Image.Image], list[int]]:
    """按等角度切出 count 个朝向，返回 (帧, 候选下标)。

    起止用取模回绕，所以「开始帧」拖到末尾也不会越界；
    period 小于候选数时只在这一圈里切，多出来的帧不参与。
    """
    total = len(frames)
    if total < 2:
        raise SpriteForgeError("至少需要 2 张候选帧才能切朝向")
    span = int(period or total)
    span = max(2, min(span, total))
    step = span / float(count)
    sign = -1 if int(direction) < 0 else 1
    indices = [int(round(start + sign * step * k)) % total for k in range(count)]
    return [frames[i] for i in indices], indices


def close_loop(frames: Sequence[Image.Image], min_period: int = 4) -> tuple[list[Image.Image], dict]:
    """从一段连续帧里截出一个真正的循环周期。

    视频模型给的动作不是周期化的，直接首尾相接一定会有跳变。
    这里按剪影做自相关：找「相隔 L 帧的两帧最像」的那个 L，它就是动作周期，
    再取一个完整周期 L 帧。相比只丢掉尾部重复帧，这样首尾姿态天然对得上，
    循环点不会突然抖一下。找不到明显周期（比如跳跃、受击这类单次动作）就原样返回。
    """
    if len(frames) < min_period * 2:
        return list(frames), {"loop": False, "reason": "帧数不足一个周期"}

    thumbs = []
    for frame in frames:
        small = frame.convert("RGBA").resize((32, 48), Image.LANCZOS)
        canvas = Image.new("RGBA", small.size, (255, 255, 255, 255))
        thumbs.append(np.asarray(Image.alpha_composite(canvas, small).convert("L"), dtype=np.float32))

    best = None
    lag_score: dict[int, float] = {}
    for period in range(min_period, len(frames) - min_period + 1):
        scores = [float(np.abs(thumbs[i + period] - thumbs[i]).mean()) for i in range(len(thumbs) - period)]
        lag_score[period] = float(np.mean(scores))
        if best is None or lag_score[period] < best[1]:
            best = (period, lag_score[period])
    if best is None:
        return list(frames), {"loop": False, "reason": "无法估算周期"}

    period, score = best
    # 真周期必须在「相邻的其它 lag」里明显凸出：随便什么长度都能让两端变像的，是伪周期
    neighbours = [lag_score[p] for p in range(period - 2, period + 3)
                  if p != period and p in lag_score and p >= min_period]
    if not neighbours or score > float(np.mean(neighbours)) * 0.7:
        return list(frames), {"loop": False, "reason": "动作不是周期性的"}

    step = float(np.mean([np.abs(thumbs[i + 1] - thumbs[i]).mean() for i in range(len(thumbs) - 1)]))
    if step < 1.2:
        # 几乎静止（比如待机微动）：任何两帧都"很像"，此时算出来的周期没有意义
        return list(frames), {"loop": False, "reason": "动作幅度太小"}
    if step <= 0 or score > step * 0.8:
        return list(frames), {"loop": False, "reason": "动作不是周期性的"}

    start = 0
    best_gap = None
    for idx in range(0, len(frames) - period):
        gap = float(np.abs(thumbs[idx + period] - thumbs[idx]).mean())
        if best_gap is None or gap < best_gap:
            best_gap, start = gap, idx
    picked = list(frames[start:start + period])
    return picked, {"loop": True, "period": period, "start": start,
                    "gap": round(float(best_gap or 0.0), 3), "step": round(step, 3)}


def drop_tail_duplicate(frames: Sequence[Image.Image], threshold: float = 2.0) -> tuple[list[Image.Image], bool]:
    """循环动作常把首帧又画了一遍：末帧和首帧几乎相同就去掉末帧，避免停顿。"""
    if len(frames) < 3:
        return list(frames), False
    first = np.asarray(frames[0].convert("RGBA").resize((32, 48)))
    last = np.asarray(frames[-1].convert("RGBA").resize((32, 48)))
    diff = float(np.abs(first.astype(np.int16) - last.astype(np.int16)).mean())
    if diff <= threshold:
        return list(frames[:-1]), True
    return list(frames), False


def qa_report(metrics: Sequence[dict]) -> dict:
    """按脚底/水平/尺度三项漂移判质检，返回可读结论与被判定项。"""
    valid = [m for m in metrics if not m.get("empty")]
    empties = len(metrics) - len(valid)
    if not valid:
        return {"pass": False, "issues": ["整组帧没有角色内容"], "feet_drift": 0.0,
                "center_drift": 0.0, "scale_drift": 0.0, "empty_frames": empties}

    feet = [m["feet"] for m in valid]
    centers = [m["center"] for m in valid]
    heights = [m["height"] for m in valid]
    feet_drift = max(feet) - min(feet)
    center_drift = max(centers) - min(centers)
    median_h = float(np.median(heights)) or 1.0
    scale_drift = (max(heights) - min(heights)) / median_h

    issues: list[str] = []
    if empties:
        issues.append(f"{empties} 帧没有角色内容")
    if feet_drift > FEET_DRIFT_MAX:
        issues.append(f"脚底漂移 {feet_drift * 100:.1f}%，超过 {FEET_DRIFT_MAX * 100:.0f}% 上限")
    if center_drift > CENTER_DRIFT_MAX:
        issues.append(f"水平偏移 {center_drift * 100:.1f}%，超过 {CENTER_DRIFT_MAX * 100:.0f}% 上限")
    if scale_drift > SCALE_DRIFT_MAX:
        issues.append(f"大小波动 {scale_drift * 100:.1f}%，超过 {SCALE_DRIFT_MAX * 100:.0f}% 上限")

    return {
        "pass": not issues,
        "issues": issues,
        "feet_drift": round(feet_drift, 4),
        "center_drift": round(center_drift, 4),
        "scale_drift": round(scale_drift, 4),
        "empty_frames": empties,
    }


# ---------------------------------------------------------------- 图集与导出

def frame_metrics(frames: Sequence[Image.Image], canvas: tuple[int, int]) -> list[dict]:
    """已排好版的帧的质检指标：脚底、水平中心、内容高度，都按画布比例给。"""
    cw, ch = canvas
    metrics: list[dict] = []
    for frame in frames:
        box = solid_bbox(frame)
        if not box:
            metrics.append({"feet": 0.0, "center": 0.0, "height": 0.0, "empty": True})
            continue
        metrics.append({
            "feet": round(box[3] / ch, 4),
            "center": round((box[0] + box[2]) / 2 / cw, 4),
            "height": round((box[3] - box[1]) / ch, 4),
            "empty": False,
        })
    return metrics


def place_on_canvas(frame: Image.Image, canvas: tuple[int, int]) -> Image.Image:
    """不对齐时的兜底：超出画布就等比缩到能放下，然后居中放置。"""
    cw, ch = canvas
    rgba = frame.convert("RGBA")
    scale = min(1.0, cw / rgba.width, ch / rgba.height)
    if scale < 1.0:
        rgba = rgba.resize((max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale))),
                           Image.LANCZOS)
    layer = Image.new("RGBA", canvas, (0, 0, 0, 0))
    layer.alpha_composite(rgba, ((cw - rgba.width) // 2, (ch - rgba.height) // 2))
    return layer


def slug(text: str, fallback: str = "action") -> str:
    """动作名转成引擎可用的标识：只用小写字母、数字、下划线。"""
    cleaned = "".join(ch if (ch.isalnum() and ch.isascii()) or ch in "-_" else ""
                      for ch in str(text or "").strip().lower())
    cleaned = cleaned.strip("-_")
    return cleaned or fallback


def build_atlas(frames: Sequence[Image.Image], canvas: tuple[int, int],
                columns: int = 8) -> tuple[Image.Image, list[dict]]:
    """按行优先排布成网格图集，返回图集与每帧在图集里的矩形。"""
    if not frames:
        raise SpriteForgeError("没有可打包的帧")
    cw, ch = canvas
    columns = max(1, min(int(columns or 8), len(frames)))
    rows = math.ceil(len(frames) / columns)
    atlas = Image.new("RGBA", (cw * columns, ch * rows), (0, 0, 0, 0))
    placements: list[dict] = []
    for index, frame in enumerate(frames):
        col, row = index % columns, index // columns
        x, y = col * cw, row * ch
        atlas.alpha_composite(frame, (x, y))
        placements.append({"x": x, "y": y, "w": cw, "h": ch})
    return atlas, placements


def build_atlas_grouped(groups: Sequence[Sequence[Image.Image]], canvas: tuple[int, int],
                        columns: int = 8) -> tuple[Image.Image, list[dict], int]:
    """按「一组动作一行」排布图集：每组的首帧都从新行开始，组末补空格。

    多动作合并成一张图集时，纯行优先会把下一组挤到上一组的空位里，
    看图难对，引擎里也难解释；按组换行后一行就是一个动作。
    """
    sizes = [len(g) for g in groups if g]
    if not sizes:
        raise SpriteForgeError("没有可打包的帧")
    cw, ch = canvas
    columns = max(1, min(int(columns or 8), max(sizes)))
    total_rows = sum(math.ceil(n / columns) for n in sizes)
    atlas = Image.new("RGBA", (cw * columns, ch * total_rows), (0, 0, 0, 0))
    placements: list[dict] = []
    row = 0
    for group in groups:
        if not group:
            continue
        for col, frame in enumerate(group):
            if col and col % columns == 0:
                row += 1
            x, y = (col % columns) * cw, row * ch
            atlas.alpha_composite(frame, (x, y))
            placements.append({"x": x, "y": y, "w": cw, "h": ch})
        row += 1
    return atlas, placements, total_rows


def build_animation_json(atlas_name: str, canvas: tuple[int, int], placements: Sequence[dict],
                         animations: Sequence[dict], columns: int = 8,
                         rows: int | None = None) -> dict:
    """animation.json（1.0）：图集 + 每个动作的帧序列与播放参数。

    结构按「帧字典 + 动作列表」组织：Godot、Pixi、Unity 都能直接读，
    不需要为每个引擎再转一次中间格式。
    """
    cw, ch = canvas
    frames: dict[str, dict] = {}
    by_action: dict[str, list[str]] = {}
    for anim in animations:
        name = anim["name"]
        keys: list[str] = []
        for idx, slot in enumerate(anim.get("slots", [])):
            key = f"{name}_{idx}"
            place = placements[slot]
            frames[key] = {
                "frame": {"x": place["x"], "y": place["y"], "w": place["w"], "h": place["h"]},
                "duration": round(1000 / max(1, int(anim.get("fps") or 12))),
                "pivot": {"x": CENTER, "y": BASELINE},
            }
            keys.append(key)
        by_action[name] = keys
    return {
        "meta": {
            "app": "islechain sprite-forge",
            "version": "1.0",
            "image": atlas_name,
            "format": "RGBA8888",
            "size": {"w": cw * columns, "h": ch * (rows or math.ceil(len(placements) / columns))},
            "frame_size": {"w": cw, "h": ch},
            "pivot": {"x": CENTER, "y": BASELINE},
        },
        "frames": frames,
        "animations": {
            name: {
                "loop": bool(next((a.get("loop") for a in animations if a["name"] == name), True)),
                "fps": int(next((a.get("fps") for a in animations if a["name"] == name), 12) or 12),
                "frames": keys,
            }
            for name, keys in by_action.items()
        },
    }


def build_godot_tres(atlas_name: str, canvas: tuple[int, int], placements: Sequence[dict],
                     animations: Sequence[dict], columns: int = 8) -> str:
    """Godot 4 的 SpriteFrames 资源（.tres）：每帧一个 AtlasTexture 子资源。"""
    cw, ch = canvas
    lines = ["[gd_resource type=\"SpriteFrames\" load_steps=2 format=3]", ""]
    lines.append(f"[ext_resource type=\"Texture2D\" path=\"res://{atlas_name}\" id=\"1_atlas\"]")
    lines.append("")
    for index, place in enumerate(placements):
        lines.append(f"[sub_resource type=\"AtlasTexture\" id=\"AtlasTexture_{index:02d}\"]")
        lines.append("atlas = ExtResource(\"1_atlas\")")
        lines.append(f"region = Rect2({place['x']}, {place['y']}, {place['w']}, {place['h']})")
        lines.append("")

    blocks = []
    for anim in animations:
        name = anim["name"]
        fps = max(1, int(anim.get("fps") or 12))
        duration = round(1.0 / fps, 4)
        entries = ", ".join(
            f'{{\n"duration": {duration},\n"texture": SubResource("AtlasTexture_{slot:02d}")\n}}'
            for slot in anim.get("slots", [])
        )
        loop = "true" if anim.get("loop") else "false"
        blocks.append(
            f'{{\n"frames": [{entries}],\n"loop": {loop},\n"name": &"{name}",\n"speed": {float(fps)}\n}}'
        )
    lines.append("[resource]")
    lines.append("animations = [" + ", ".join(blocks) + "]")
    lines.append("")
    return "\n".join(lines)


def _gif_frame(frame: Image.Image) -> Image.Image:
    """RGBA → 带透明索引的 P 模式，避免 GIF 出现黑底方块。"""
    alpha = frame.getchannel("A")
    palette = frame.convert("RGB").quantize(colors=255, method=Image.MEDIANCUT)
    palette.paste(255, mask=alpha.point(lambda a: 255 if a < 32 else 0))
    palette.info["transparency"] = 255
    return palette


def save_gif(frames: Sequence[Image.Image], path: str | Path, fps: int) -> str:
    if not frames:
        raise SpriteForgeError("没有可导出 GIF 的帧")
    duration = max(20, int(round(1000 / max(1, int(fps)))))
    images = [_gif_frame(f) for f in frames]
    images[0].save(
        str(path), save_all=True, append_images=images[1:], duration=duration,
        loop=0, disposal=2, transparency=255, optimize=False,
    )
    return str(path)
