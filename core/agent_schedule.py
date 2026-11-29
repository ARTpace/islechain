"""Persistent lease for scheduled text-only role runs."""

import asyncio
import json
import logging
from pathlib import Path
import time

from core.json_store import atomic_write_json
from core.user_paths import ability_path


def tick_records(root):
    """角色域统一布局后，定时任务只认全局 schedules 目录，不再扫 accounts/*。"""
    return sorted(Path(ability_path(root, "schedules")).glob("*.json"))


async def tick(root, execute, boot, now=None):
    now = time.time() if now is None else now
    for path in tick_records(root):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if record.get("status") == "running":
            if record.get("boot") == boot:
                continue
            record.update(status="interrupted", result="上次运行因服务重启中断")
        elif not record.get("enabled") or record.get("next_run", float("inf")) > now:
            continue
        else:
            interval = record["interval_minutes"] * 60
            if interval:
                missed = int((now - record["next_run"]) // interval)
                record["next_run"] += (missed + 1) * interval
            else:
                record["enabled"] = False
            record.update(status="running", boot=boot, last_run=now, result="")
            atomic_write_json(path, record, ensure_ascii=False)
            try:
                record["result"] = (await asyncio.wait_for(
                    execute(record, ability_path(root, "library")), timeout=120))[:16000]
                record["status"] = "done"
            except Exception:
                record.update(status="error", result="运行失败，请检查角色和模型渠道")
        history = record.setdefault("history", [])
        history.append({
            "at": record.get("last_run", now),
            "status": record["status"],
            "result": record["result"],
        })
        record["history"] = history[-10:]
        atomic_write_json(path, record, ensure_ascii=False)


async def worker(root, execute, boot):
    from routers.ability_packs import auto_summarize_accounts, deduplicate_memory_file

    next_cleanup = 0
    auto_task = None

    async def run_auto_summary():
        try:
            await auto_summarize_accounts(root)
        except Exception:
            logging.getLogger(__name__).exception("Role memory auto summary failed")

    while True:
        try:
            await tick(root, execute, boot)
            if time.monotonic() >= next_cleanup:
                next_cleanup = time.monotonic() + 86400
                for path in Path(ability_path(root, "personas")).glob("*/memory.json"):
                    try:
                        deduplicate_memory_file(path)
                    except (OSError, ValueError, TypeError, KeyError):
                        logging.getLogger(__name__).exception("Role memory cleanup failed")
                # 总结要走模型，可能几十秒；不占住这个循环，否则按分钟的定时任务会被推迟。
                if auto_task is None or auto_task.done():
                    auto_task = asyncio.create_task(run_auto_summary())
        except (OSError, ValueError, TypeError, KeyError):
            logging.getLogger(__name__).exception("Scheduled role scan failed")
        await asyncio.sleep(5)
