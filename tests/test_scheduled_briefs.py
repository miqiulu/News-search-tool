"""Exercise the actual asyncio scheduler with isolated data and fake models."""
import asyncio
import datetime as dt
from contextlib import closing
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED

from app import api, db, scheduler
from app.analyzer import summarizer
from app.config import AIConf, secrets, settings
from app.date_utils import utc_sql


@pytest.fixture(autouse=True)
def isolated_briefs(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "db_path", lambda: tmp_path / "briefs.db")
    monkeypatch.setattr(settings, "ai", AIConf())
    monkeypatch.setattr(settings.scheduler, "enabled", True)
    monkeypatch.setattr(secrets, "chatanywhere_api_key", "fixture")
    monkeypatch.setattr(secrets, "openrouter_api_key", "")
    monkeypatch.setattr(scheduler, "COLLECTORS", {})


def test_scheduled_briefs_run_in_event_loop_and_publish(monkeypatch):
    midnight = dt.datetime(2027, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(scheduler, "local_now", lambda: midnight)
    calls = {}
    published = {}

    async def generate(start, end, kind, group):
        await asyncio.sleep(0)
        calls[kind] = (start, end, group)
        return {"kind": kind}

    def publish(topic, item):
        assert topic == "summary"
        assert item["kind"] in calls
        published[item["kind"]] = item["group_name"]

    monkeypatch.setattr(summarizer, "generate_daily_summary", generate)
    monkeypatch.setattr(api, "publish", publish)

    async def exercise():
        done = asyncio.Event()
        results = {}

        def completed(event):
            results[event.job_id] = event.exception
            if len(results) == 3:
                done.set()

        sched = scheduler.start_scheduler()
        try:
            sched.add_listener(completed, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
            assert {job.id for job in sched.get_jobs()} == {
                "ai:morning-summary", "ai:midday-summary", "ai:evening-summary"
            }
            for job in sched.get_jobs():
                job.modify(next_run_time=dt.datetime.now(dt.timezone.utc))
            await asyncio.wait_for(done.wait(), timeout=5)
            assert not any(results.values()), results
        finally:
            scheduler.shutdown_scheduler()

    asyncio.run(exercise())
    midday = midnight + dt.timedelta(hours=13)
    assert calls == {
        "daily": (midnight - dt.timedelta(days=1), midnight, "昨日财经总结"),
        "intraday": (midnight, midday, "今日午间总结"),
        "evening": (midday, midnight + dt.timedelta(days=1), "今日晚间总结"),
    }
    assert published == {kind: window[2] for kind, window in calls.items()}


@pytest.mark.parametrize("enabled,key", [(False, "fixture"), (True, ""), (True, "   ")])
def test_unavailable_ai_skips_jobs_but_explains_manual_failure(monkeypatch, enabled, key):
    monkeypatch.setattr(settings.ai, "enabled", enabled)
    monkeypatch.setattr(secrets, "chatanywhere_api_key", key)

    async def exercise():
        sched = scheduler.start_scheduler()
        try:
            assert sched.get_jobs() == []
            assert await summarizer.generate_daily_summary() is None
        finally:
            scheduler.shutdown_scheduler()

    asyncio.run(exercise())
    with closing(db.get_conn()) as conn:
        row = conn.execute("SELECT status, error FROM summary_runs").fetchone()
        assert row["status"] == "failed"
        assert row["error"] == ("未配置 CHATANYWHERE_API_KEY" if enabled else "AI 分析已关闭")


def test_empty_window_never_builds_clients(monkeypatch):
    db.init_db()
    primary, fallback = Mock(return_value=AsyncMock()), Mock(return_value=AsyncMock())
    monkeypatch.setattr(summarizer, "create_ai_client", primary)
    monkeypatch.setattr(summarizer, "create_fallback_client", fallback)
    assert asyncio.run(summarizer.generate_daily_summary()) is None
    primary.assert_not_called()
    fallback.assert_not_called()
    with closing(db.get_conn()) as conn:
        row = conn.execute("SELECT status, error FROM summary_runs").fetchone()
        assert tuple(row) == ("failed", "没有可用的已分析新闻")


def test_summary_prioritizes_impact_before_limits_and_closes_failed_client(monkeypatch):
    db.init_db()
    start = dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)
    end = start + dt.timedelta(days=1)
    with closing(db.get_conn()) as conn:
        source = conn.execute("INSERT INTO sources(name, kind) VALUES ('test', 'flash')")
        for i, impact in enumerate(["high", "medium", "medium"] + ["low"] * 296 + ["none", "none"]):
            item = conn.execute(
                """INSERT INTO news_items(source_id, dedup_key, title, collected_at, analysis_status)
                   VALUES (?, ?, ?, ?, 'analyzed')""",
                (source.lastrowid, str(i), f"item-{i}", utc_sql(start + dt.timedelta(seconds=i))),
            )
            conn.execute(
                """INSERT INTO analyses(news_item_id, model, prompt_version, industry, impact)
                   VALUES (?, 'test', 'v1', '金融', ?)""",
                (item.lastrowid, impact),
            )
        conn.commit()
        rows = summarizer._fetch_grouped(conn, utc_sql(start), utc_sql(end))["金融"]
        assert len(rows) == 300
        assert [r["impact"] for r in rows] == ["high", "medium", "medium"] + ["low"] * 296 + ["none"]
        assert rows[-1]["title"] == "item-300"

    client = AsyncMock()
    complete = AsyncMock(side_effect=RuntimeError("模型调用失败"))
    monkeypatch.setattr(summarizer, "create_ai_client", lambda: client)
    monkeypatch.setattr(summarizer, "create_fallback_client", lambda: None)
    monkeypatch.setattr(summarizer, "_complete_summary", complete)
    assert asyncio.run(summarizer.generate_daily_summary(start, end)) is None
    prompt = complete.await_args.args[2][1]["content"]
    assert prompt.count("- [") == 15
    assert [line.split(" | ")[0] for line in prompt.splitlines() if line.startswith("- ")][:4] == [
        "- [high] item-0", "- [medium] item-2", "- [medium] item-1", "- [low] item-298",
    ]
    client.close.assert_awaited_once()
    with closing(db.get_conn()) as conn:
        row = conn.execute("SELECT status, error FROM summary_runs").fetchone()
        assert tuple(row) == ("failed", "模型调用失败")
