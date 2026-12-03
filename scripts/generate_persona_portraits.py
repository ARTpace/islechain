"""批量为人设生成 16-bit 像素风角色立绘。

- 已有立绘的人设默认跳过，`--force` 可覆盖；
- 失败的人设记录到汇总，不中断其余任务；
- 不消耗额度的预检：`--dry-run` 只打印将使用的渠道、模型与岗位映射。

用法示例:
    python scripts/generate_persona_portraits.py
    python scripts/generate_persona_portraits.py --limit 5
    python scripts/generate_persona_portraits.py --only 制作人
    python scripts/generate_persona_portraits.py --provider webapi --model bt_gpt_image/gpt-image-2.5
    python scripts/generate_persona_portraits.py --force --delay 3
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
import importlib  # noqa: E402
ability_packs = importlib.import_module("routers.ability_packs")  # noqa: E402


def resolve_channel(provider_id: str, model: str):
    providers = main.load_api_providers()
    if provider_id:
        prov = next((p for p in providers if p["id"] == provider_id), None)
        if not prov:
            raise SystemExit(f"未找到图像渠道: {provider_id}")
    else:
        usable = [p for p in providers
                  if p.get("enabled") is not False and p.get("image_models")]
        if not usable:
            raise SystemExit("没有可用的图像渠道，请先在 API 设置里配置，或用 --provider/--model 指定")
        # 贴纸风靠「粗描边 + 平涂 + 头身比」，弱模型会画成细线成人比例。
        # 实测优先级：gpt-image > nano-banana > seedream，都没有才退回第一个渠道。
        priority = ('gpt-image-2.5', 'gpt-image-2.6', 'nano-banana-pro', 'nano-banana', 'seedream')
        usable.sort(key=lambda p: min(
            [priority.index(tag) for tag in priority
             if any(tag in model for model in p["image_models"])] or [len(priority)]))
        prov = usable[0]
    models = prov.get("image_models") or []
    if not model:
        for tag in ('gpt-image-2.5', 'nano-banana-pro', 'seedream'):
            hit = next((m for m in models if tag in m), None)
            if hit:
                model = hit
                break
        model = model or (models[0] if models else "")
    return prov["id"], model


def select_personas(only: str, force: bool):
    rows = list(ability_packs.personas(include_hidden=True))
    picked = []
    for item in rows:
        if only and only not in (item.get("name") or ""):
            continue
        if not force and item.get("thumbnail"):
            continue
        picked.append(item)
    return picked


async def main_async(args):
    provider_id, model = resolve_channel(args.provider, args.model)
    personas = select_personas(args.only, args.force)
    if args.limit:
        personas = personas[:args.limit]
    print(f"渠道={provider_id} 模型={model} 待生成={len(personas)} 张")
    if not personas:
        return

    if args.dry_run:
        for item in personas:
            key = ability_packs._portrait_key(item)
            print(f"[{key:10s}] {item['id']}  {item['name']}")
            print("         prompt:", ability_packs.portrait_prompt(item)[:120], "...")
        return

    ok, skipped, failed = 0, 0, []
    for index, item in enumerate(personas, 1):
        label = f"{item['id']} {item['name']}"
        try:
            print(f"[{index}/{len(personas)}] 生成 {label} ...", flush=True)
            await ability_packs.generate_persona_portrait(item, provider_id, model, username=None)
            ok += 1
        except Exception as exc:  # 单张失败不中断批次
            failed.append((label, str(exc)))
            print(f"  失败: {exc}", flush=True)
        if args.delay and index < len(personas):
            time.sleep(args.delay)

    print("\n===== 汇总 =====")
    print(f"成功 {ok} 张，失败 {len(failed)} 张")
    for label, err in failed:
        print(f"  - {label}: {err}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="批量生成人设像素立绘")
    parser.add_argument("--provider", default="", help="图像渠道 ID，留空取第一个启用渠道")
    parser.add_argument("--model", default="", help="图像模型名，留空取渠道默认模型")
    parser.add_argument("--only", default="", help="只生成名称包含该子串的人设")
    parser.add_argument("--limit", type=int, default=0, help="最多生成多少张")
    parser.add_argument("--delay", type=float, default=2.0, help="两张之间间隔秒数，默认 2")
    parser.add_argument("--force", action="store_true", help="覆盖已有立绘")
    parser.add_argument("--dry-run", action="store_true", help="只打印映射与 prompt，不调用生图")
    args = parser.parse_args()
    asyncio.run(main_async(args))
