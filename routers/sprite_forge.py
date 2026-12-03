"""精灵集工具：动作视频 → 抽帧抠像对齐 → 图集与引擎导出。

前缀: /api/sprite-forge
只做本地确定性处理，不触发任何模型生成；动作视频由页面调用既有的
/api/canvas-video 产出，再拿 url 回到这里加工。
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import main as _main
from core import sprite_forge as sf

router = APIRouter()


class ProcessRequest(BaseModel):
    video_url: str = ""
    action: str = ""
    view: str = "front"
    frames: int = 8
    canvas_w: int = 256
    canvas_h: int = 384
    tolerance: int = 0  # 0 = 自动选容差
    matte: bool = True
    align: bool = True


class PackAction(BaseModel):
    name: str = ""
    label: str = ""
    loop: bool = True
    fps: int = 12
    frames: list[str] = []


class TurntableRequest(BaseModel):
    video_url: str = ""
    candidates: int = 32          # 候选帧数（从整段视频等距抽）
    start: int = -1               # 0 度所在候选帧；-1 = 自动
    direction: int = 1            # 1 = 候选帧时间正序转，-1 = 反向
    count: int = 8
    canvas_w: int = 256
    canvas_h: int = 384
    tolerance: int = 0
    front_ref: str = ""           # 可选：正面立绘，用于自动定位 0 度


class PackRequest(BaseModel):
    actions: list[PackAction] = []
    canvas_w: int = 256
    canvas_h: int = 384
    columns: int = 8
    filename: str = ""


@router.get("/api/sprite-forge/actions")
async def sprite_actions():
    """动作清单与提示词模板：前端不再自己抄一份动作定义。"""
    return {
        "actions": sf.action_catalog(),
        "views": sf.view_catalog(),
        "directions": sf.direction_catalog(),
        "turn_prompt": sf.turn_prompt(),
        "presets": [{"w": w, "h": h} for w, h in sf.CANVAS_PRESETS],
        "limits": {
            "frames": [sf.FRAME_MIN, sf.FRAME_MAX],
            "fps": [sf.FPS_MIN, sf.FPS_MAX],
            "candidates": [sf.TURN_MIN, sf.TURN_MAX],
        },
        "defaults": {"frames": 8, "fps": 12, "canvas_w": 256, "canvas_h": 384, "tolerance": 26,
                     "view": "front", "candidates": 32},
        "quality": {
            "feet_drift": sf.FEET_DRIFT_MAX,
            "center_drift": sf.CENTER_DRIFT_MAX,
            "scale_drift": sf.SCALE_DRIFT_MAX,
        },
    }


@router.get("/api/sprite-forge/turn-prompt")
async def sprite_turn_prompt(style: str = ""):
    return {"prompt": sf.turn_prompt(style)}


@router.get("/api/sprite-forge/prompt")
async def sprite_prompt(action: str, style: str = "", view: str = "front"):
    try:
        facing = sf.view_info(view)
        return {"action": action, "view": facing["id"], "prompt": sf.action_prompt(action, style, facing["id"])}
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/sprite-forge/process")
async def sprite_process(payload: ProcessRequest, request: Request):
    """单个动作：抽帧 → 抠像 → 对齐 → 质检，产出可直接打包的帧。"""
    username = _main.require_valid_token(_main.request_auth_token(request))
    try:
        spec = sf.normalize_spec(payload.canvas_w, payload.canvas_h, payload.frames, 12)
        action = sf.action_info(payload.action)
        facing = sf.view_info(payload.view)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    source = _main.output_file_from_url(payload.video_url)
    if not source or not os.path.isfile(source):
        raise HTTPException(status_code=400, detail="只支持工具内生成或已上传的视频")

    directory, prefix = _main.media_paths.resolve_media_dir(
        owner=_main.get_user_dirname(username) or "", feature="sprite-forge",
        kind="image", ext=".png", root=_main.OUTPUT_DIR,
    )
    canvas = spec["canvas"]
    stamp = os.urandom(3).hex()

    def _run() -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="sprite-forge-") as work:
            paths = sf.extract_frames(source, work, spec["frames"], prefix=action["id"],
                                      fps=spec["fps"])
            # 容差 0 表示自动：浅灰底 + 浅色头发按固定值会整片吃掉，先按最外圈探一档给整组共用
            tolerance = int(payload.tolerance or 0)
            if payload.matte and tolerance <= 0:
                with _main.Image.open(paths[0]) as probe:
                    probe.load()
                    tolerance = sf.auto_tolerance(probe)
            frames = [sf.matte_frame(p, tolerance=tolerance) if payload.matte
                      else _open_rgba(p) for p in paths]
            dropped = False
            loop_info: dict[str, Any] = {"loop": False, "reason": "非循环动作"}
            if action.get("loop"):
                # 先从连续帧里截一个完整周期（首尾姿态对得上），不行再退回丢尾帧
                frames, loop_info = sf.close_loop(frames)
                if not loop_info.get("loop"):
                    frames, dropped = sf.drop_tail_duplicate(frames)
            if payload.align:
                frames, metrics = sf.align_frames(frames, canvas)
            else:
                frames, metrics = _fit_canvas(frames, canvas), sf.frame_metrics(frames, canvas)
            report = sf.qa_report(metrics)

            saved: list[dict[str, Any]] = []
            for index, frame in enumerate(frames):
                name = f"sprite-{action['id']}-{facing['suffix']}-{stamp}-{index:02d}.png"
                frame.save(os.path.join(directory, name))
                saved.append({"url": f"{prefix}/{name}", "index": index,
                              "feet": metrics[index]["feet"], "center": metrics[index]["center"],
                              "height": metrics[index]["height"]})
        return {"frames": saved, "metrics": metrics, "qa": report, "dropped_tail": dropped,
                "loop_fit": loop_info, "tolerance": tolerance}

    try:
        result = await asyncio.to_thread(_run)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # ffmpeg / IO 意外
        raise HTTPException(status_code=500, detail=f"处理失败：{str(exc)[:200]}") from exc

    result.update({"action": action["id"], "label": action["label"], "loop": bool(action.get("loop")),
                   "view": facing["id"], "view_label": facing["label"],
                   "canvas": {"w": canvas[0], "h": canvas[1]}, "fps": spec["fps"]})
    return result


@router.post("/api/sprite-forge/turntable")
async def sprite_turntable(payload: TurntableRequest, request: Request):
    """一条转圈视频 → 对齐好的候选帧 + 八个朝向。

    候选帧整组返回，前端的「拖时间轴重切」只是换下标，不用再跑一次抠像。
    """
    username = _main.require_valid_token(_main.request_auth_token(request))
    try:
        spec = sf.normalize_spec(payload.canvas_w, payload.canvas_h, 8, 12)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    count = int(payload.count or 8)
    if not 4 <= count <= 16:
        raise HTTPException(status_code=400, detail="朝向数需在 4–16 之间")
    candidates = max(sf.TURN_MIN, min(sf.TURN_MAX, int(payload.candidates or 32)))

    source = _main.output_file_from_url(payload.video_url)
    if not source or not os.path.isfile(source):
        raise HTTPException(status_code=400, detail="只支持工具内生成或已上传的视频")

    ref_path = _main.output_file_from_url(payload.front_ref) if payload.front_ref else None
    ref = _open_rgba(ref_path) if ref_path and os.path.isfile(ref_path) else None

    directory, prefix = _main.media_paths.resolve_media_dir(
        owner=_main.get_user_dirname(username) or "", feature="sprite-forge",
        kind="image", ext=".png", root=_main.OUTPUT_DIR,
    )
    canvas = spec["canvas"]
    stamp = os.urandom(3).hex()

    def _run() -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="sprite-turn-") as work:
            # 不给 fps：转圈要看整段，等距抽才是均匀角度
            paths = sf.extract_frames(source, work, candidates, prefix="turn")
            tolerance = int(payload.tolerance or 0)
            if tolerance <= 0:
                with _main.Image.open(paths[0]) as probe:
                    probe.load()
                    tolerance = sf.auto_tolerance(probe)
            frames = [sf.matte_frame(p, tolerance=tolerance) for p in paths]
            frames, _ = sf.align_frames(frames, canvas)

            ref_frame = None
            if ref is not None:
                ref_tol = sf.auto_tolerance(ref)
                ref_frame = sf.cut_out(ref, tolerance=ref_tol)
            auto_front, ref_gap = sf.match_front(frames, ref_frame)
            start = int(payload.start) if payload.start >= 0 else auto_front
            start %= len(frames)
            profile = sf.turn_profile(frames, start)
            cuts, indices = sf.cut_directions(frames, start=start, direction=payload.direction,
                                              count=count)

            saved_candidates = []
            for index, frame in enumerate(frames):
                name = f"turn-{stamp}-c{index:02d}.png"
                frame.save(os.path.join(directory, name))
                saved_candidates.append({"url": f"{prefix}/{name}", "index": index})

            catalog = sf.direction_catalog()
            if count == len(catalog):
                meta = [{"id": item["id"], "label": item["label"], "deg": item["deg"]} for item in catalog]
            else:
                meta = [{"id": f"deg{round(360 * k / count)}", "label": f"{round(360 * k / count)}°",
                         "deg": round(360 * k / count)} for k in range(count)]
            saved_cuts = []
            for item, index, frame in zip(meta, indices, cuts, strict=False):
                name = f"turn-{stamp}-{item['id']}.png"
                frame.save(os.path.join(directory, name))
                saved_cuts.append({**item, "index": index, "url": f"{prefix}/{name}"})

        return {"candidates": saved_candidates, "directions": saved_cuts, "candidate_count": len(frames),
                "count": count, "tolerance": tolerance,
                "turn": {"start": start, "auto_start": auto_front, "ref_gap": ref_gap,
                         "direction": -1 if int(payload.direction) < 0 else 1,
                         "period": len(frames), **{k: v for k, v in profile.items() if k != "profile"}}}

    try:
        result = await asyncio.to_thread(_run)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"转圈截帧失败：{str(exc)[:200]}") from exc

    result["canvas"] = {"w": canvas[0], "h": canvas[1]}
    return result


@router.post("/api/sprite-forge/pack")
async def sprite_pack(payload: PackRequest, request: Request):
    """多个动作合成一张图集，并导出 animation.json / GIF / Godot 资源。"""
    username = _main.require_valid_token(_main.request_auth_token(request))
    if not payload.actions:
        raise HTTPException(status_code=400, detail="还没有可打包的动作")
    try:
        spec = sf.normalize_spec(payload.canvas_w, payload.canvas_h, 8, 12)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    canvas = spec["canvas"]

    resolved: list[dict[str, Any]] = []
    total = 0
    for item in payload.actions:
        paths = []
        for url in item.frames:
            path = _main.output_file_from_url(url)
            if not path or not os.path.isfile(path):
                raise HTTPException(status_code=400, detail=f"{item.name or item.label} 的帧文件已不存在")
            paths.append(path)
        if not paths:
            raise HTTPException(status_code=400, detail=f"{item.name or item.label} 没有帧")
        total += len(paths)
        resolved.append({"name": sf.slug(item.name or item.label), "label": item.label or item.name,
                         "loop": bool(item.loop), "fps": int(item.fps or 12), "paths": paths})
    if total > 96:
        raise HTTPException(status_code=400, detail="单次最多打包 96 帧")

    directory, prefix = _main.media_paths.resolve_media_dir(
        owner=_main.get_user_dirname(username) or "", feature="sprite-forge",
        kind="export", ext=".png", root=_main.OUTPUT_DIR,
    )
    stem = _main.sanitize_export_filename(payload.filename or "sprite", "sprite")
    stamp = os.urandom(3).hex()

    def _run() -> dict[str, Any]:
        frames, placements, animations, offset = [], [], [], 0
        groups = []
        for item in resolved:
            slots = list(range(offset, offset + len(item["paths"])))
            group_frames = []
            for path in item["paths"]:
                with _main.Image.open(path) as handle:
                    handle.load()
                    frame = handle.convert("RGBA")
                frames.append(frame)
                group_frames.append(frame)
            groups.append(group_frames)
            animations.append({"name": item["name"], "loop": item["loop"], "fps": item["fps"], "slots": slots})
            offset += len(item["paths"])

        columns = payload.columns or 8
        atlas, placements, rows = sf.build_atlas_grouped(groups, canvas, columns=columns)
        atlas_name = f"{stem}-{stamp}-atlas.png"
        atlas_path = os.path.join(directory, atlas_name)
        atlas.save(atlas_path)

        data = sf.build_animation_json(atlas_name, canvas, placements, animations, columns=columns, rows=rows)
        json_name = f"{stem}-{stamp}-animation.json"
        with open(os.path.join(directory, json_name), "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)

        tres_name = f"{stem}-{stamp}-sprite-frames.tres"
        with open(os.path.join(directory, tres_name), "w", encoding="utf-8") as handle:
            handle.write(sf.build_godot_tres(atlas_name, canvas, placements, animations,
                                            columns=payload.columns or 8))

        # 每个动作单独一个 GIF：混在一起播会看成「一段连续动作」，实际是三段互相跳切
        gifs = []
        for item, anim in zip(resolved, animations, strict=False):
            single = f"{stem}-{stamp}-{anim['name']}.gif"
            sf.save_gif([frames[slot] for slot in anim["slots"]],
                        os.path.join(directory, single), anim["fps"])
            gifs.append({"url": f"{prefix}/{single}", "name": single,
                         "action": anim["name"], "label": item["label"]})

        return {
            "atlas": {"url": f"{prefix}/{atlas_name}", "name": atlas_name,
                      "width": atlas.width, "height": atlas.height},
            "animation": {"url": f"{prefix}/{json_name}", "name": json_name},
            "godot": {"url": f"{prefix}/{tres_name}", "name": tres_name},
            "gif": gifs[0] if gifs else None,
            "gifs": gifs,
            "frames": len(frames),
            "actions": [{"name": a["name"], "label": a["label"], "frames": len(a["paths"]),
                         "fps": a["fps"], "loop": a["loop"]} for a in resolved],
        }

    try:
        result = await asyncio.to_thread(_run)
    except sf.SpriteForgeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"打包失败：{str(exc)[:200]}") from exc

    result["canvas"] = {"w": canvas[0], "h": canvas[1]}
    return result


def _open_rgba(path: str):
    with _main.Image.open(path) as handle:
        handle.load()
        return handle.convert("RGBA")


def _fit_canvas(frames, canvas):
    """不对齐时只做居中放置，尺寸原样保留 —— 让用户能看到「没开对齐」的真实差距。"""
    return [sf.place_on_canvas(frame, canvas) for frame in frames]
