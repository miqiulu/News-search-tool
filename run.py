#!/usr/bin/env python3
"""财经新闻雷达 — 一键启动。

用法:
  .venv/bin/python run.py                 # 启动 Web + 调度器
  .venv/bin/python run.py --collect       # 立即跑一轮所有采集器后退出
  .venv/bin/python run.py --analyze       # 立即跑一轮 AI 分析后退出
  .venv/bin/python run.py --import-seed   # 重新导入股票清单后退出
  .venv/bin/python run.py --report        # 立即生成每日简报后退出
"""
import asyncio
import sys

from app import db
from app.config import settings


def _collect() -> None:
    from app.collectors import COLLECTORS

    async def _run() -> None:
        db.prune_old_news()
        for name in COLLECTORS:
            cls = COLLECTORS[name]
            conf = getattr(settings.collectors, name, None)
            if conf is not None and not conf.enabled:
                print(f"[{name}] 已禁用，跳过")
                continue
            res = await cls().run_once()
            print(
                f"[{name}] fetched={res.fetched} inserted={res.inserted} dup={res.duplicates}"
                f" skipped_old={res.skipped_old} skipped_undated={res.skipped_undated}"
                f" errors={len(res.errors)}"
            )

    asyncio.run(_run())


def _analyze(max_items: int | None = None) -> None:
    from app.analyzer.pipeline import run_analysis_batch

    async def _run() -> None:
        n = await run_analysis_batch(max_items=max_items)
        print(f"分析完成: {n} 条")

    asyncio.run(_run())


def _import_seed() -> None:
    from app.stock_universe import import_seed

    n = import_seed()
    print(f"股票清单导入完成: {n} 家新公司")


def _report() -> None:
    from app.analyzer.summarizer import generate_daily_summary
    from app.date_utils import day_bounds, local_now
    import datetime as dt

    async def _run() -> None:
        yesterday = (local_now().date() - dt.timedelta(days=1)).isoformat()
        start, _ = day_bounds(yesterday)
        r = await generate_daily_summary(
            start, start + dt.timedelta(days=1), "daily", "昨日财经总结"
        )
        print(f"日报生成: {r}")

    asyncio.run(_run())


if __name__ == "__main__":
    db.init_db()
    if "--collect" in sys.argv:
        _collect()
    elif "--analyze" in sys.argv:
        _analyze()
    elif "--import-seed" in sys.argv:
        _import_seed()
    elif "--report" in sys.argv:
        _report()
    else:
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
