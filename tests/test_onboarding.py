"""Regression cases for a fresh checkout, unavailable models and feed failures."""
import asyncio
import json
from contextlib import closing
from unittest.mock import AsyncMock

import httpx
import pytest

from app import db, scheduler
from app.analyzer import worker
from app.api import routes
from app.collectors import CollectResult
from app.collectors.google_news import GoogleNewsCollector
from app.config import AIConf, GoogleNewsConf, secrets, settings
from app.date_utils import local_now


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "db_path", lambda: tmp_path / "onboarding.db")
    monkeypatch.setattr(settings, "ai", AIConf())
    monkeypatch.setattr(settings.collectors, "google_news",
                        GoogleNewsConf(queries=["demo"], request_gap_seconds=0))
    monkeypatch.setattr(secrets, "chatanywhere_api_key", "")
    monkeypatch.setattr(secrets, "openrouter_api_key", "")
    db.init_db()


@pytest.mark.parametrize(
    "ai,background,primary,fallback,mode,can_summarize",
    [
        (True, True, "", "", "missing_key", False),
        (True, True, " ", " ", "missing_key", False),
        (False, True, "fixture", "", "disabled", False),
        (True, False, "fixture", "", "manual", True),
        (True, True, "", "fixture", "ready", False),
        (True, True, "fixture", "", "ready", True),
    ],
)
def test_refresh_reports_actual_analysis_availability(
    monkeypatch, ai, background, primary, fallback, mode, can_summarize
):
    monkeypatch.setattr(settings.ai, "enabled", ai)
    monkeypatch.setattr(settings.ai, "background_analysis", background)
    monkeypatch.setattr(secrets, "chatanywhere_api_key", primary)
    monkeypatch.setattr(secrets, "openrouter_api_key", fallback)
    monkeypatch.setattr(scheduler, "run_collectors_once", AsyncMock(return_value=[
        CollectResult(name="source", fetched=1, inserted=1)
    ]))
    batch = AsyncMock(return_value=0)
    monkeypatch.setattr(worker, "run_analysis_batch", batch)

    async def run():
        status = routes.collect_status()
        assert not status["auto_running"] and status["collection_status"] == "idle"
        assert status["analysis_mode"] == mode
        assert status["summary_configured"] is can_summarize
        result = await routes.refresh_news()
        assert "fixture" not in json.dumps([status, result])
        await worker.wait_for_analysis()
        assert result["analysis_started"] is (mode == "ready")
        assert result["analysis_scope"] == ("today-first" if mode == "ready" else "none")
        assert batch.await_count == int(mode == "ready")
        assert not worker.analysis_running()

    asyncio.run(run())


def test_failed_queries_are_distinct_from_an_empty_feed(monkeypatch):
    collector = GoogleNewsCollector()
    fetch = AsyncMock(side_effect=[
        httpx.ReadTimeout("one"), httpx.ReadTimeout("two"),
        [], [],
    ])
    monkeypatch.setattr(collector, "_fetch_query", fetch)
    failed = asyncio.run(collector.run_once())
    assert routes._collection_payload([failed])["collection_status"] == "failed"
    assert "2/2" in failed.errors[0]
    monkeypatch.setattr(collector, "_backoff_until", 0)
    empty = asyncio.run(collector.run_once())
    assert not empty.errors and not empty.fetched
    assert routes._collection_payload([empty])["collection_status"] == "success"
    assert routes._collection_payload([])["collection_status"] == "disabled"


def test_partial_google_failure_keeps_stories_and_counts_duplicates(monkeypatch):
    now = local_now()
    article = {"title": "模拟新闻", "published_at": now.isoformat(), "market_tags": ["HK"]}
    collector = GoogleNewsCollector()
    fetch = AsyncMock(side_effect=[
        [article.copy()], httpx.ReadTimeout("fixture"),
        [article.copy()], [],
    ])
    monkeypatch.setattr(collector, "_fetch_query", fetch)
    result = asyncio.run(collector.run_once())
    assert (result.fetched, result.inserted, result.duplicates) == (1, 1, 0)
    assert routes._collection_payload([result])["collection_status"] == "partial"
    assert "1/2" in result.errors[0]
    repeated = asyncio.run(collector.run_once())
    assert repeated.inserted == 0 and repeated.duplicates == 1 and not repeated.errors
    with closing(db.get_conn()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0] == 1


def test_invalid_feed_is_not_a_successful_empty_result():
    async def request(body):
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=body))
        async with httpx.AsyncClient(transport=transport) as session:
            return await GoogleNewsCollector()._fetch_query(session, "demo", "en-US", "US", "US:en")

    with pytest.raises(ValueError, match="RSS"):
        asyncio.run(request(b"<html>temporarily unavailable</html>"))
    assert asyncio.run(request(b'<rss version="2.0"><channel></channel></rss>')) == []


@pytest.mark.parametrize("sort", ["recent", "impact", "popular"])
def test_sort_uses_instants_instead_of_timestamp_text(sort):
    # 15:02 in Shanghai precedes 07:57 UTC. SQLite storage also uses UTC with a space.
    times = ["2026-12-30T15:02:00+08:00", "2026-12-30T07:57:00+00:00", "2026-12-30 07:59:00"]
    with closing(db.get_conn()) as conn:
        source = db.get_or_create_source(conn, "time", "api")
        for i, timestamp in enumerate(times):
            conn.execute(
                "INSERT INTO news_items(source_id,dedup_key,title,published_at) VALUES(?,?,?,?)",
                (source, str(i), str(i), timestamp),
            )
        conn.commit()
    result = routes.list_news(date="2026-12-30", sort=sort, limit=50, offset=0)
    assert [item["title"] for item in result["items"]] == ["2", "1", "0"]


def test_financial_search_treats_wildcards_as_text():
    with closing(db.get_conn()) as conn:
        source = db.get_or_create_source(conn, "literal", "flash")
        for i, (title, summary) in enumerate([
            ("预计涨 10%", "标的 A_B"),
            ("预计涨 100 元", "标的 A1B"),
            ("ABC!_报告", "利润增长 10%"),
        ]):
            conn.execute(
                "INSERT INTO news_items(source_id,dedup_key,title,summary) VALUES(?,?,?,?)",
                (source, str(i), title, summary),
            )
        conn.commit()

    def search(text):
        return {i["title"] for i in routes.list_news(q=text, limit=50, offset=0)["items"]}

    assert search("10%") == {"预计涨 10%", "ABC!_报告"}
    assert search("a_b") == {"预计涨 10%"}
    assert search("!_") == {"ABC!_报告"}


def test_partial_with_only_duplicates_matches_automatic_status(monkeypatch):
    from app import api

    monkeypatch.setattr(settings.ai, "enabled", False)
    result = CollectResult(name="feed", fetched=1, duplicates=1, errors=["timeout"])
    monkeypatch.setattr(scheduler, "run_collector_once", AsyncMock(return_value=result))
    events = []
    monkeypatch.setattr(api, "publish", lambda topic, data: events.append(data))
    asyncio.run(scheduler._auto_collect_job("feed"))
    manual = routes._collection_payload([result])
    assert events[0]["collection_status"] == manual["collection_status"] == "partial"


def test_unverified_dates_are_not_promoted_to_current_news(monkeypatch):
    collector = GoogleNewsCollector()
    monkeypatch.setattr(collector, "fetch", AsyncMock(return_value=[
        {"title": "无时间"},
        {"title": "时间未知", "published_at": "unavailable"},
        {"title": "日期有效", "published_at": local_now().isoformat()},
    ]))
    result = asyncio.run(collector.run_once())
    assert result.inserted == 1
    assert result.skipped_undated == 2
    assert result.skipped_old == 0
    assert routes._collection_payload([result])["skipped_undated"] == 2
    with closing(db.get_conn()) as conn:
        assert conn.execute("SELECT title FROM news_items").fetchone()[0] == "日期有效"
