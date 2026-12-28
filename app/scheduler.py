"""启动生命周期与手动采集编排。"""
from __future__ import annotations

import logging
import datetime as dt
import asyncio
import time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from . import db
from .config import settings
from .collectors import COLLECTORS, CollectResult
from .date_utils import day_bounds, local_now

logger = logging.getLogger(__name__)

_scheduler: AsyncIOScheduler | None = None
_collector_locks: dict[str, asyncio.Lock] = {}
_auto_jobs: dict[str, object] = {}


def _parse_hm(value: str) -> tuple[int, int]:
    hour, minute = (int(x) for x in value.split(":"))
    return hour, minute


def _summary_job(kind: str, group_name: str, start: dt.datetime, end: dt.datetime) -> None:
    import asyncio

    async def run() -> None:
        from .analyzer.summarizer import generate_daily_summary

        try:
            await generate_daily_summary(start, end, kind, group_name)
            from .api import publish
            publish("summary", {"kind": kind, "group_name": group_name})
        except Exception:
            logger.exception("简报生成异常: %s", group_name)

    asyncio.create_task(run())


def _run_morning_summary() -> None:
    now = local_now()
    previous = (now.date() - dt.timedelta(days=1)).isoformat()
    start, _ = day_bounds(previous)
    end = start + dt.timedelta(days=1)
    _summary_job("daily", "昨日财经总结", start, end)


def _run_midday_summary() -> None:
    today = local_now().date().isoformat()
    start, _ = day_bounds(today)
    # 固定到 13:00，保证重复执行命中同一个时间窗口并覆盖旧简报。
    end = start + dt.timedelta(hours=13)
    _summary_job("intraday", "今日午间总结", start, end)


def _run_evening_summary() -> None:
    today = local_now().date().isoformat()
    start, _ = day_bounds(today)
    _summary_job("evening", "今日晚间总结", start + dt.timedelta(hours=13), start + dt.timedelta(days=1))


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    db.init_db()
    tz = ZoneInfo(settings.ai.timezone)
    sched = AsyncIOScheduler(timezone=tz)

    if settings.scheduler.enabled:
        for name, cls in COLLECTORS.items():
            conf = getattr(settings.collectors, name, None)
            if conf is None or not conf.enabled:
                continue
            interval = max(10, int(getattr(conf, "interval_seconds", cls.interval_seconds)))
            job = sched.add_job(
                _auto_collect_job,
                IntervalTrigger(seconds=interval, timezone=tz),
                args=[name],
                id=f"collector:auto:{name}",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=interval,
                next_run_time=local_now(),
            )
            _auto_jobs[name] = job

    if settings.scheduler.enabled and settings.ai.enabled:
        mh, mm = _parse_hm(settings.ai.morning_summary_time)
        ih, im = _parse_hm(settings.ai.midday_summary_time)
        eh, em = _parse_hm(settings.ai.evening_summary_time)
        sched.add_job(
            _run_morning_summary,
            CronTrigger(hour=mh, minute=mm, timezone=tz),
            id="ai:morning-summary",
            replace_existing=True,
        )
        sched.add_job(
            _run_midday_summary,
            CronTrigger(hour=ih, minute=im, timezone=tz),
            id="ai:midday-summary",
            replace_existing=True,
        )
        sched.add_job(
            _run_evening_summary,
            CronTrigger(hour=eh, minute=em, timezone=tz),
            id="ai:evening-summary",
            replace_existing=True,
        )

    sched.start()
    _scheduler = sched
    logger.info("调度器已启动（时区 %s）", tz)
    return sched


async def run_collectors_once() -> list:
    """受控并发执行一轮启用采集器，并按配置顺序返回结果。"""
    db.prune_old_news()
    jobs = []
    for name in COLLECTORS:
        cls = COLLECTORS[name]
        conf = getattr(settings.collectors, name, None)
        if conf is not None and not conf.enabled:
            continue
        jobs.append((name, cls))

    semaphore = asyncio.Semaphore(max(1, settings.collectors.max_concurrency))

    async def run_one(name, cls):
        async with semaphore:
            return await run_collector_once(name, cls)

    results = await asyncio.gather(*(run_one(name, cls) for name, cls in jobs))
    return list(results)


async def run_collector_once(name: str, cls=None) -> CollectResult:
    """Run one source with a shared lock used by scheduled and manual runs."""
    if cls is None:
        cls = COLLECTORS[name]
    lock = _collector_locks.setdefault(name, asyncio.Lock())
    async with lock:
        started = time.perf_counter()
        try:
            result = await cls().run_once()
        except Exception as exc:
            logger.exception("[%s] 手动采集异常: %s", name, exc)
            result = CollectResult(name=name, errors=[str(exc)])
        logger.info(
            "[%s] 采集完成 %.2fs fetched=%s inserted=%s duplicates=%s errors=%s",
            name, time.perf_counter() - started, result.fetched,
            result.inserted, result.duplicates, len(result.errors),
        )
        return result


def auto_collection_running(name: str | None = None) -> bool:
    """Whether automatic collector jobs are registered and active."""
    if _scheduler is None or not _scheduler.running:
        return False
    if name:
        return name in _auto_jobs
    return bool(_auto_jobs)


def auto_collection_sources() -> list[str]:
    return list(_auto_jobs)


async def _auto_collect_job(name: str) -> None:
    """Scheduled source fetch followed by pending-only AI analysis."""
    from .config import settings as current_settings

    result = await run_collector_once(name)
    if result.errors and result.inserted:
        status = "partial"
    elif result.errors:
        status = "failed"
    else:
        status = "success"
    analysis_started = False
    analysis_is_running = False
    if current_settings.ai.enabled and current_settings.ai.background_analysis:
        from .analyzer.worker import analysis_running, start_background_analysis

        analysis_started = start_background_analysis(today_first=True, include_failed=False)
        analysis_is_running = analysis_running()
    from .api import publish

    publish(
        "collection",
        {
            "source": name,
            "fetched": result.fetched,
            "inserted": result.inserted,
            "duplicates": result.duplicates,
            "skipped_old": result.skipped_old,
            "collection_status": status,
            "collector_errors": ([{"name": name, "errors": result.errors}] if result.errors else []),
            "sources": [{"name": name, "fetched": result.fetched, "inserted": result.inserted,
                         "duplicates": result.duplicates, "skipped_old": result.skipped_old,
                         "errors": result.errors}],
            "analysis_started": analysis_started,
            "analysis_running": analysis_is_running,
            "analysis_scope": "today-first" if analysis_started else "none",
        },
    )


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
    _auto_jobs.clear()
