"""Persistent lease for scheduled text-only role runs."""

import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
import time

from core.json_store import atomic_write_json, atomic_write_text
from core.user_paths import ability_path

FAIL_LIMIT = 3
DAILY_LIMIT = 50


def _notify(record, key):
    """执行完给页面铃铛推一条；推不出去不影响调度。"""
    try:
        from core import notifications

        first = next((line for line in str(record.get("task") or "").splitlines() if line.strip()), "定时任务")
        label = first.strip()[:60]
        ok = record.get("status") == "done"
        notifications.push(("完成：" if ok else "失败：") + label,
                           str(record.get("result") or "")[:600],
                           owner=str(record.get("persona_id") or ""), kind="schedule")
    except Exception:
        logging.getLogger(__name__).warning("定时任务通知发送失败", exc_info=True)


def tick_records(root):
    """角色域统一布局后，定时任务只认全局 schedules 目录，不再扫 accounts/*。"""
    return sorted(Path(ability_path(root, "schedules")).glob("*.json"))


def desk_inbox(schedule_path):
    return schedule_path.with_suffix('') / 'jian.md'


def desk_result_log(schedule_path):
    return desk_inbox(schedule_path).with_name('exec-log.md')


def next_cron_run(expression, after, offset_minutes):
    from croniter import croniter

    if len(expression.split()) != 5:
        raise ValueError('请输入五段 Cron 表达式')
    start = datetime.fromtimestamp(after, timezone(timedelta(minutes=offset_minutes)))
    return croniter(expression, start, max_years_between_matches=5).get_next(datetime).timestamp()


async def tick(root, execute, boot, now=None, *, event_bus=None, scan_desk=True):
    now = time.time() if now is None else now
    library = ability_path(root, "library")
    for path in tick_records(root):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        desk_trigger = record.get('desk_trigger') is True
        if desk_trigger and not scan_desk:
            continue
        owner = record.get('owner') if desk_trigger else None
        if desk_trigger and not owner:
            continue
        if record.get("status") == "running":
            if record.get("boot") == boot:
                continue
            record.update(status="interrupted", result="上次运行因服务重启中断")
        elif not record.get("enabled") or (not desk_trigger and record.get("next_run", float("inf")) > now):
            continue
        else:
            desk_input = ''
            interval = record.get("interval_minutes", 0) * 60
            if desk_trigger:
                from core.party_files import read_desk_input
                try:
                    desk_input = read_desk_input(desk_inbox(path).parent)
                except (OSError, ValueError):
                    continue
                if not desk_input:
                    continue
                fingerprint = sha256(desk_input.encode('utf-8')).hexdigest()
                previous = record.get('desk_fingerprints', [])
                if fingerprint in previous:
                    continue
                # ponytail: keep the recent fingerprints with the schedule's persisted lease.
                record['desk_fingerprints'] = [*previous[-127:], fingerprint]
            elif record.get("cron"):
                record["next_run"] = next_cron_run(record["cron"], now, record["utc_offset_minutes"])
            elif interval:
                missed = int((now - record["next_run"]) // interval)
                record["next_run"] += (missed + 1) * interval
            else:
                record["enabled"] = False
            today = datetime.now().strftime("%Y-%m-%d")
            ran_today = int(record.get("run_count") or 0) if record.get("run_day") == today else 0
            if ran_today >= DAILY_LIMIT:
                record["result"] = "今天已触发 %d 次，达到每日上限，明天继续" % DAILY_LIMIT
                record["last_status"] = "capped"
                atomic_write_json(path, record, ensure_ascii=False)
                continue
            record.update(run_day=today, run_count=ran_today + 1)
            record.update(status="running", boot=boot, last_run=now, result="")
            atomic_write_json(path, record, ensure_ascii=False)
            if event_bus is not None:
                event_bus.publish('schedule', 'schedule_running', path.stem, owner=owner)
            try:
                execution_record = dict(record, desk_input=desk_input) if desk_trigger else record
                record["result"] = (await asyncio.wait_for(
                    execute(execution_record, library), timeout=120))[:16000]
                record["status"] = "done"
            except Exception:
                record.update(status="error", result="运行失败，请检查角色和模型渠道")
            # 连续失败 3 次自动暂停，别让坏任务一直烧额度
            if record["status"] == "error":
                streak = int(record.get("fail_streak") or 0) + 1
                record["fail_streak"] = streak
                if streak >= FAIL_LIMIT:
                    record["enabled"] = False
                    record["paused_reason"] = "连续失败 %d 次，已自动暂停" % FAIL_LIMIT
                    record["result"] = (record.get("result") or "") + "\n" + record["paused_reason"]
            else:
                record["fail_streak"] = 0
                record.pop("paused_reason", None)
        history = record.setdefault("history", [])
        history.append({
            "at": record.get("last_run", now),
            "status": record["status"],
            "result": record["result"],
        })
        record["history"] = history[-10:]
        atomic_write_json(path, record, ensure_ascii=False)
        if desk_trigger:
            try:
                from core.generation_data import sanitize
                lines = [f'## {datetime.fromtimestamp(item["at"]).isoformat(timespec="seconds")} · {item["status"]}\n\n'
                         + sanitize(item['result']) for item in record['history']]
                atomic_write_text(desk_result_log(path), '\n\n'.join(lines) + '\n')
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                logging.getLogger(__name__).warning('书桌运行日志暂不可写', exc_info=True)
        if not desk_trigger and record.get("status") in ("done", "error"):
            _notify(record, path.stem)
        if event_bus is not None:
            event_bus.publish('schedule', f"schedule_{record['status']}", path.stem, owner=owner)


def _watch_desk(root, wake):
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer

    directory = Path(ability_path(root, 'schedules')).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    loop = asyncio.get_running_loop()

    class DeskChanges(FileSystemEventHandler):
        def on_any_event(self, event):
            if event.is_directory or event.event_type not in {'modified', 'created', 'moved', 'closed'}:
                return
            path = Path(event.dest_path or event.src_path)
            if path.name == 'jian.md' and path.parent.parent == directory:
                loop.call_soon_threadsafe(wake.set)

    observer = Observer()
    observer.schedule(DeskChanges(), str(directory), recursive=True)
    observer.start()
    return observer


async def worker(root, execute, boot, *, event_bus=None, pump_party=None, bind_party_wake=None):
    from core.persona_memory_timeline import logical_day
    from routers.ability_packs import (
        auto_summarize_accounts, deduplicate_memory_file, distill_longterm_role_memory, distill_yesterday_role_memory,
        dream_role_memories, retry_archived_role_summaries,
    )

    cleanup_day = None
    next_auto_summary = 0
    auto_task = None
    wake = asyncio.Event()
    desk_scan_due = 0
    party_timer = None

    def schedule_party():
        nonlocal party_timer
        if party_timer is not None:
            party_timer.cancel()
        delay = pump_party()
        party_timer = (asyncio.get_running_loop().call_later(delay, schedule_party)
                       if delay is not None else None)
    try:
        observer = _watch_desk(root, wake)
    except (ImportError, OSError, RuntimeError):
        observer = None
        logging.getLogger(__name__).warning('书桌文件监听暂不可用，沿用轮询', exc_info=True)

    async def run_auto_summary():
        try:
            await retry_archived_role_summaries(root)
            await auto_summarize_accounts(root)
            await distill_yesterday_role_memory(root)
            await distill_longterm_role_memory(root)
            await dream_role_memories(root)
        except Exception:
            logging.getLogger(__name__).exception("Role memory auto summary failed")

    try:
        if bind_party_wake is not None:
            bind_party_wake(schedule_party)
            schedule_party()
        while True:
            try:
                now = time.monotonic()
                scan_desk = not observer or not observer.is_alive() or wake.is_set() or now >= desk_scan_due
                wake.clear()
                await tick(root, execute, boot, event_bus=event_bus, scan_desk=scan_desk)
                if scan_desk:
                    desk_scan_due = now + 300
                day = logical_day(datetime.now())
                if day != cleanup_day:
                    cleanup_day = day
                    directory = Path(ability_path(root, "personas"))
                    memory_files = set(directory.glob("*/memory.json"))
                    memory_files.update(path.parents[1] / "memory.json" for path in directory.glob("*/memory/facts.md"))
                    for path in sorted(memory_files):
                        try:
                            deduplicate_memory_file(path)
                        except (OSError, ValueError, TypeError, KeyError):
                            logging.getLogger(__name__).exception("Role memory cleanup failed")
                if now >= next_auto_summary and (auto_task is None or auto_task.done()):
                    auto_task = asyncio.create_task(run_auto_summary())
                    next_auto_summary = now + 1800
            except (OSError, ValueError, TypeError, KeyError):
                logging.getLogger(__name__).exception("Scheduled role scan failed")
            if observer is None:
                await asyncio.sleep(5)
            else:
                try:
                    await asyncio.wait_for(wake.wait(), timeout=5)
                except TimeoutError:
                    pass
    finally:
        if bind_party_wake is not None:
            bind_party_wake(None)
        if party_timer is not None:
            party_timer.cancel()
        if auto_task is not None and not auto_task.done():
            auto_task.cancel()
            await asyncio.gather(auto_task, return_exceptions=True)
        if observer is not None:
            observer.stop()
            await asyncio.to_thread(observer.join, 5)
