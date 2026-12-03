"""一张图出多个【不同】角色，再切成各自立绘入库——用 4 格图把生图次数压到 1/4。

用法：
    python scripts/generate_persona_sheet.py --dry-run --limit 8
    python scripts/generate_persona_sheet.py --limit 8
    python scripts/generate_persona_sheet.py            # 全部缺图的
    python scripts/generate_persona_sheet.py --force     # 连已有立绘的也重画

每张图 2×2 = 4 个角色（1024x1536 → 每格 512×768，正好是缩略图尺寸）。
失败只跳过该组、不中断；已入库的角色默认跳过，可断点续跑。
"""
import argparse
import asyncio
import importlib
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
importlib.reload(main) if False else None  # noqa: E402
ability_packs = importlib.import_module("routers.ability_packs")  # noqa: E402
from core.persona_template import apply_role, build_group_sheet_prompt  # noqa: E402

GROUP = 4
COLUMNS, ROWS = 2, 2
SIZE = "1024x1536"


def resolve_channel(provider_id: str, model: str):
    providers = main.load_api_providers()
    if provider_id:
        prov = next((p for p in providers if p["id"] == provider_id), None)
        if not prov:
            raise SystemExit(f"未找到图像渠道: {provider_id}")
    else:
        usable = [p for p in providers if p.get("enabled") is not False and p.get("image_models")]
        if not usable:
            raise SystemExit("没有可用的图像渠道")
        priority = ("gpt-image-2.5", "gpt-image-2.6", "nano-banana-pro", "nano-banana", "seedream")
        usable.sort(key=lambda p: min(
            [priority.index(tag) for tag in priority
             if any(tag in model for model in p["image_models"])] or [len(priority)]))
        prov = usable[0]
    models = prov.get("image_models") or []
    if not model:
        for tag in ("gpt-image-2.5", "nano-banana-pro", "seedream"):
            hit = next((m for m in models if tag in m), None)
            if hit:
                model = hit
                break
        model = model or (models[0] if models else "")
    return prov["id"], model


def persona_look(item):
    seed = item.get("id") or item.get("name") or "persona"
    return apply_role(ability_packs.normalize_look(item.get("look"), seed), item)


def select(only: str, force: bool, limit: int):
    rows = list(ability_packs.personas(include_hidden=True))
    picked = [r for r in rows if not only or only in (r.get("name") or "")]
    if not force:
        picked = [r for r in picked if not r.get("thumbnail")]
    picked.sort(key=lambda r: (r.get("source") or "", r.get("name") or ""))
    if limit:
        picked = picked[:limit]
    return picked


def split_sheet(url: str, items: list) -> list:
    """把 2×2 图集切成 4 张，按各自身高档位归一化，落到 thumbnails 目录。"""
    from PIL import Image

    root = Path(main.OUTPUT_DIR).resolve()
    if not url.startswith("/output/"):
        raise RuntimeError("生图渠道未返回已保存的图片")
    source = (root / url.removeprefix("/output/")).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise RuntimeError("生图结果文件不存在")

    target = ability_packs._library_dir() / "thumbnails"
    target.mkdir(parents=True, exist_ok=True)

    thumbs, avatars = [], []
    with Image.open(source) as opened:
        sheet = opened.convert("RGBA")
        width, height = sheet.size
        for index, item in enumerate(items):
            row, col = divmod(index, COLUMNS)
            tile = sheet.crop((col * width // COLUMNS, row * height // ROWS,
                               (col + 1) * width // COLUMNS, (row + 1) * height // ROWS))
            corners = [tile.getpixel(p) for p in
                       [(0, 0), (tile.width - 1, 0), (0, tile.height - 1),
                        (tile.width - 1, tile.height - 1)]]
            with tempfile.TemporaryDirectory(dir=target) as folder:
                tmp = Path(folder) / "tile.png"
                if all(pixel[3] >= 240 for pixel in corners):
                    tile.save(tmp)
                    ability_packs._cutout_background(tmp, tmp)
                    with Image.open(tmp) as cut:
                        tile = cut.copy()
            alpha = tile.getchannel("A").point(lambda value: 255 if value >= 96 else 0)
            box = alpha.getbbox()
            if not box:
                raise RuntimeError(f"第 {index + 1} 格是空的")
            tile = ability_packs._defringe_portrait(tile.crop(box))
            tier = (persona_look(item).get("height") or "mid")
            tile = ability_packs._frame_portrait(tile, tier)
            name = uuid.uuid4().hex + ".png"
            tile.save(target / name, "PNG")
            thumbs.append("/api/packs/persona-thumbnails/" + name)
            from core import portrait_library
            avatar = portrait_library.make_avatar(target / name, ability_packs._library_dir(), item["id"], force=True)
            avatars.append("/api/packs/persona-avatars/" + avatar.name if avatar else "")
    # 立绘切完就丢掉拼图原图，别在 output 里留 2MB 中间件
    try:
        source.unlink(missing_ok=True)
    except OSError:
        pass
    return thumbs, avatars


def commit(items: list, thumbs: list, avatars: list):
    records = ability_packs._persona_overrides()
    for item, thumb, avatar in zip(items, thumbs, avatars):
        records[item["id"]] = {**records.get(item["id"], item),
                               "thumbnail": thumb, "avatar": avatar, "avatar_style": "portrait"}
    main.atomic_write_json(ability_packs._persona_file(), records,
                           ensure_ascii=False, indent=2)


async def run(args):
    provider_id, model = resolve_channel(args.provider, args.model)
    people = select(args.only, args.force, args.limit)
    groups = [people[i:i + GROUP] for i in range(0, len(people), GROUP)]
    print(f"渠道={provider_id} 模型={model} 待生成角色={len(people)} 张图={len(groups)} 组", flush=True)
    if not people:
        return

    if args.dry_run:
        for group in groups:
            looks = [persona_look(p) for p in group]
            prompt = build_group_sheet_prompt(group, looks, COLUMNS, ROWS)
            print("----", [p["name"] for p in group])
            print(prompt[:500], "...")
        return

    provider = main._resolve_image_provider(provider_id)
    done = failed = 0
    for index, group in enumerate(groups, 1):
        names = " / ".join(p.get("name") or p["id"] for p in group)
        print(f"[{index}/{len(groups)}] {names}", flush=True)
        started = time.time()
        try:
            looks = [persona_look(p) for p in group]
            prompt = build_group_sheet_prompt(group, looks, COLUMNS, ROWS)
            result = await main.build_online_image_result(
                main.OnlineImageRequest(prompt=prompt, size=SIZE, feature="persona-portrait",
                                        provider_id=provider_id, model=model,
                                        protocol=provider["protocol"]),
                username=None,
            )
            images = result.get("images") or []
            if not images:
                raise RuntimeError("生图渠道没有返回图片")
            thumbs, avatars = split_sheet(images[0], group)
            commit(group, thumbs, avatars)
            done += len(group)
            print(f"  ok {len(group)} 张 {time.time() - started:.0f}s", flush=True)
        except Exception as exc:  # noqa: BLE001
            failed += len(group)
            print(f"  失败: {exc}", flush=True)
        if args.delay and index < len(groups):
            time.sleep(args.delay)

    print(f"\n===== 汇总 成功 {done} 失败 {failed} =====")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="一张图多个角色，批量生成人设立绘")
    parser.add_argument("--provider", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--only", default="")
    parser.add_argument("--limit", type=int, default=0, help="最多处理多少个角色")
    parser.add_argument("--delay", type=float, default=2.0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    asyncio.run(run(parser.parse_args()))
