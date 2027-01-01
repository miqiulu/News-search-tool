"""后台 AI 分析 worker，保证同一时间只有一个分析循环。"""
from __future__ import annotations

import asyncio
import logging
import inspect

from .client import background_analysis_mode
from .pipeline import run_analysis_batch

logger = logging.getLogger(__name__)
_task: asyncio.Task | None = None


async def _run_until_empty(today_first: bool = False, include_failed: bool = True) -> None:
    try:
        retry_failed = include_failed
        while True:
            kwargs = {"today_first": True, "include_failed": retry_failed} if today_first else {"include_failed": retry_failed}
            # Keep compatibility with lightweight test doubles and older integrations.
            if "include_failed" not in inspect.signature(run_analysis_batch).parameters:
                kwargs.pop("include_failed", None)
            processed = await run_analysis_batch(**kwargs)
            retry_failed = False
            if not processed:
                return
            await asyncio.sleep(0)
    except Exception:
        logger.exception("后台 AI 分析异常，worker 已停止")


def start_background_analysis(today_first: bool = False, include_failed: bool = True) -> bool:
    """Start one worker if none is active. Return whether a new task started."""
    global _task
    if background_analysis_mode() != "ready":
        return False
    if _task is not None and not _task.done():
        return False
    _task = asyncio.create_task(
        _run_until_empty(today_first=today_first, include_failed=include_failed),
        name="news-ai-analysis",
    )
    return True


def analysis_running() -> bool:
    return _task is not None and not _task.done()


async def wait_for_analysis() -> None:
    if _task is not None:
        try:
            await _task
        except Exception:
            logger.exception("后台 AI 分析异常")
