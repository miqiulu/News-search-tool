"""Smoke 测试：DB / 种子 / 采集器 / API。

用法：.venv/bin/python -m pytest tests/ -q
"""
import asyncio
import datetime as dt
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

# 允许从项目根导入 app
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.db as db
from app.api import router
from app.api import routes as api_routes
from app.stock_universe import import_seed
from app.text_utils import clean_text, infer_market_tags
from app.date_utils import local_now, recent_three_day_bounds


def test_db_schema(tmp_path):
    p = tmp_path / "t.db"
    db.init_db(p)
    conn = db.get_conn(p)
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()
    for t in ("news_items", "analyses", "companies", "tickers", "watchlist",
              "summaries", "notifications", "collector_state"):
        assert t in tables, f"缺表 {t}"


def test_seed_import_is_idempotent_and_uses_requested_database(tmp_path, monkeypatch):
    p = tmp_path / "seed-import.db"
    db.init_db(p)
    seed = tmp_path / "seed.csv"
    seed.write_text(
        "name_zh,name_en,primary_market,industry,ticker_symbol,ticker_market,"
        "ticker_exchange,alias1,alias2,alias3\n"
        "示例科技,Example Technology,HK,科技,0001.HK,HK,SEHK,示例,Example,0001\n"
        "演示软件,Demo Software,US,软件,DEMO,US,NASDAQ,演示,Demo,\n",
        encoding="utf-8",
    )

    import app.stock_universe.import_universe as imp
    original_get_conn = db.get_conn
    monkeypatch.setattr(
        imp.db,
        "get_conn",
        lambda path=None: original_get_conn(path or p),
    )

    assert imp.import_seed(seed) == 2
    assert imp.import_seed(seed) == 0

    conn = original_get_conn(p)
    try:
        assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM tickers").fetchone()[0] == 2
        aliases = {
            row[0]
            for row in conn.execute("SELECT alias FROM company_aliases").fetchall()
        }
        assert {"示例", "Example", "0001.HK", "演示", "DEMO"} <= aliases
    finally:
        conn.close()


def test_dedup_key_stable():
    from app.collectors.base import dedup_key_for, normalize_title
    a = dedup_key_for("腾讯 宣布 回购！", "2026-08-16T10:00:00")
    b = dedup_key_for("腾讯宣布回购!", "2026-08-16T10:00:00")
    assert a == b
    assert normalize_title("a b-c") == normalize_title("abc")


def test_api_routes_exist():
    paths = {r.path for r in router.routes}
    for p in ("/api/news", "/api/news/{item_id}", "/api/industries", "/api/companies",
              "/api/hot", "/api/summaries", "/api/watchlist", "/api/events", "/api/health",
              "/api/refresh", "/api/collect"):
        assert p in paths, f"缺路由 {p}"


def test_all_api_operations_are_public(monkeypatch, tmp_path):
    """The open deployment does not require an administrator cookie."""
    # Keep this API test away from the developer's real local database.
    _use_temp_db(monkeypatch, tmp_path)
    from fastapi.testclient import TestClient
    import app.main as main
    monkeypatch.setattr(main.secrets, "access_token", "")

    # Constructing TestClient without the lifespan keeps this test isolated from
    # the real scheduler and background collectors.
    client = TestClient(main.app, raise_server_exceptions=False)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/collect/status").status_code == 200
    from app.config import settings
    monkeypatch.setattr(settings.ai, "background_analysis", False)

    async def fake_collect():
        return {"inserted": 0, "fetched": 0, "duplicates": 0, "sources": []}

    monkeypatch.setattr(api_routes, "_collect_for_refresh", fake_collect)
    assert client.post("/api/refresh").status_code == 200
    monkeypatch.setattr(settings.ai, "enabled", False)
    assert client.post("/api/analyze").status_code == 200
    # A missing item reaches the endpoint (404), rather than being stopped by
    # authentication middleware (401/403).
    assert client.delete("/api/watchlist/999999").status_code == 404


def test_text_cleaning_and_market_inference():
    assert clean_text('<a href="https://example.com">新闻&nbsp;标题</a>') == "新闻 标题"
    assert clean_text("FranÃ§ais") == "Français"
    assert "HK" in infer_market_tags("港股 腾讯")
    assert "US" in infer_market_tags("US stock market")


def test_existing_news_migration_cleans_text(tmp_path):
    p = tmp_path / "legacy.db"
    db.init_db(p)
    conn = db.get_conn(p)
    source_id = db.get_or_create_source(conn, "google_news", "rss")
    conn.execute(
        """INSERT INTO news_items
           (source_id, dedup_key, title, summary, market_tags, language)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (source_id, "legacy-key", "<b>FranÃ§ais</b>", '<a href="x">港股&nbsp;标题</a>', "[]", "zh"),
    )
    conn.commit()
    conn.close()
    db.init_db(p)
    conn = db.get_conn(p)
    row = conn.execute("SELECT title, summary, market_tags FROM news_items").fetchone()
    conn.close()
    assert row["title"] == "Français"
    assert row["summary"] == "港股 标题"
    assert "HK" in row["market_tags"]


def test_duplicate_news_tracks_distinct_sources(tmp_path):
    from app.collectors.base import BaseCollector

    class DummyCollector(BaseCollector):
        name = "dummy"

        async def fetch(self, session):
            return []

    p = tmp_path / "t.db"
    db.init_db(p)
    conn = db.get_conn(p)
    try:
        source_a = db.get_or_create_source(conn, "source-a", "rss")
        source_b = db.get_or_create_source(conn, "source-b", "rss")
        collector = DummyCollector()
        item = {"title": "同一条新闻", "published_at": local_now().replace(microsecond=0).isoformat()}
        assert collector._insert_one(conn, source_a, item) is True
        assert collector._insert_one(conn, source_b, item) is False
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM news_sources").fetchone()[0] == 2
    finally:
        conn.close()


def test_duplicate_news_detects_cleaned_legacy_title(tmp_path):
    """A stale legacy dedup key must not allow the same title back in."""
    from app.collectors.base import BaseCollector

    class DummyCollector(BaseCollector):
        name = "dummy-legacy"

        async def fetch(self, session):
            return []

    p = tmp_path / "legacy-dedup.db"
    db.init_db(p)
    conn = db.get_conn(p)
    source_id = db.get_or_create_source(conn, "dummy-legacy", "rss")
    published_at = local_now().replace(microsecond=0).isoformat()
    conn.execute(
        """INSERT INTO news_items
           (source_id, dedup_key, title, published_at, market_tags)
           VALUES (?, ?, ?, ?, '[]')""",
        (source_id, "stale-key", "同一条新闻", published_at),
    )
    conn.commit()
    assert DummyCollector()._insert_one(
        conn,
        source_id,
        {"title": "同一条新闻", "published_at": published_at},
    ) is False
    assert conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0] == 1
    conn.close()


def test_collector_accepts_recent_three_shanghai_days_and_prioritizes_today(monkeypatch, tmp_path):
    from datetime import timedelta
    from app.collectors.base import BaseCollector

    _use_temp_db(monkeypatch, tmp_path)
    now = local_now().replace(microsecond=0)
    window_start, _ = recent_three_day_bounds(now)

    class DummyCollector(BaseCollector):
        name = "window-collector"

        def __init__(self):
            self.seen = []

        async def fetch(self, session):
            return [
                {"title": "前天新闻", "published_at": (window_start + timedelta(hours=1)).isoformat()},
                {"title": "较早新闻", "published_at": (now - timedelta(hours=2)).isoformat()},
                {"title": "今天最新", "published_at": (now - timedelta(minutes=1)).isoformat()},
                {"title": "三天前", "published_at": (window_start - timedelta(minutes=1)).isoformat()},
                {"title": "未来新闻", "published_at": (now + timedelta(minutes=1)).isoformat()},
                {"title": "坏时间", "published_at": "not-a-date"},
            ]

        def _insert_one(self, conn, source_id, item):
            self.seen.append(item["title"])
            return super()._insert_one(conn, source_id, item)

    collector = DummyCollector()
    result = asyncio.run(collector.run_once())
    assert result.fetched == 6
    assert result.inserted == 3
    assert result.skipped_old == 2
    assert result.skipped_undated == 1
    assert collector.seen == ["今天最新", "较早新闻", "前天新闻"]


def test_summary_continues_when_provider_hits_length(monkeypatch):
    from app.analyzer import summarizer

    class Choice:
        def __init__(self, content, finish_reason):
            self.message = type("Message", (), {"content": content})()
            self.finish_reason = finish_reason

    class Client:
        def __init__(self):
            self.calls = 0

            class Chat:
                pass

            self.chat = Chat()
            self.chat.completions = self

        async def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return type("Response", (), {"choices": [Choice("## 今日财经速览\n### 银行\n- 要点", "length")]})()
            return type("Response", (), {"choices": [Choice("## 风险提示\n- 风险已补充", "stop")]})()

    client = Client()
    monkeypatch.setattr(summarizer.settings.ai, "summary_max_tokens", 1200)
    monkeypatch.setattr(summarizer.settings.ai, "summary_continuation_rounds", 2)
    output = asyncio.run(summarizer._complete_summary(client, "test", [{"role": "user", "content": "x"}]))
    assert "### 银行" in output
    assert "## 风险提示" in output
    assert client.calls == 2


def test_mobile_tools_are_collapsible_and_high_contrast():
    root = Path(__file__).resolve().parent.parent
    html = (root / "app/web/index.html").read_text(encoding="utf-8")
    css = (root / "app/web/style.css").read_text(encoding="utf-8")
    positions = [html.index(f'data-panel="{name}"') for name in ("industry", "calendar", "hot")]
    assert positions == sorted(positions)
    assert html.index('id="summary-drawer"') < html.index('data-panel="hot"')
    assert html.count('data-collapse-target=') >= 4
    assert ".collapsible-panel:not(.is-open) .panel-body" in css
    assert ".summary-drawer:not(.open) .summary-mobile-body" in css
    assert ".badge.ind { background: #254e47" in css
    assert ".subject-company { background: #244f9f" in css


def test_ai_json_response_parser():
    from types import SimpleNamespace
    from app.analyzer.pipeline import _extract_result

    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content='{"items":[{"id":1,"market_tags":["CN"]}]}'
                )
            )
        ]
    )
    assert _extract_result(response)["items"][0]["market_tags"] == ["CN"]


def test_retention_prunes_old_news_and_keeps_current_window(tmp_path, monkeypatch):
    from app import date_utils

    fixed_now = dt.datetime(2026, 8, 16, 12, 0, tzinfo=date_utils.local_tz())
    monkeypatch.setattr(date_utils, "local_now", lambda: fixed_now)
    p = tmp_path / "retention.db"
    db.init_db(p)
    conn = db.get_conn(p)
    source_id = db.get_or_create_source(conn, "test", "rss")
    conn.execute(
        """INSERT INTO news_items (source_id, dedup_key, title, published_at)
           VALUES (?, ?, ?, ?)""",
        (source_id, "old", "old", "2026-06-30T15:59:00+00:00"),
    )
    conn.execute(
        """INSERT INTO news_items (source_id, dedup_key, title, published_at)
           VALUES (?, ?, ?, ?)""",
        (source_id, "new", "new", "2026-07-01T00:01:00+00:00"),
    )
    conn.commit()
    conn.close()
    db.init_db(p)
    conn = db.get_conn(p)
    titles = {r["title"] for r in conn.execute("SELECT title FROM news_items")}
    conn.close()
    assert "old" not in titles
    assert "new" in titles


def test_background_worker_runs_batches(monkeypatch):
    import asyncio
    import app.analyzer.worker as worker

    monkeypatch.setattr(worker, "background_analysis_mode", lambda: "ready")
    calls = []

    async def fake_batch():
        calls.append(True)
        return 1 if len(calls) < 3 else 0

    monkeypatch.setattr(worker, "run_analysis_batch", fake_batch)

    async def run_worker():
        assert worker.start_background_analysis() is True
        await worker.wait_for_analysis()

    asyncio.run(run_worker())
    assert len(calls) == 3


def _use_temp_db(monkeypatch, tmp_path):
    path = tmp_path / "feature.db"
    db.init_db(path)
    monkeypatch.setattr(db, "db_path", lambda: path)
    return path


def test_news_window_is_half_open_and_allows_final_midnight_bucket(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    conn = db.get_conn()
    source_id = db.get_or_create_source(conn, "window-test", "rss")
    conn.executemany(
        """INSERT INTO news_items (source_id, dedup_key, title, published_at, market_tags)
           VALUES (?, ?, ?, ?, '[]')""",
        [
            (source_id, "inside", "inside", "2026-08-19T16:30:00+00:00"),
            (source_id, "boundary", "boundary", "2026-08-19T17:00:00+00:00"),
        ],
    )
    conn.commit()
    conn.close()

    result = api_routes.list_news(
        date="2026-08-20",
        start="2026-08-20T00:00",
        end="2026-08-20T01:00",
        limit=50,
        offset=0,
    )
    assert result["total"] == 1
    assert result["items"][0]["title"] == "inside"
    assert result["window"]["start"].startswith("2026-08-20T00:00")

    with pytest.raises(api_routes.HTTPException) as exc:
        api_routes.list_news(
            start="2026-08-20T23:00",
            end="2026-08-21T01:00",
            limit=50,
            offset=0,
        )
    assert exc.value.status_code == 400

    final_hour = api_routes.list_news(
        date="2026-08-20",
        start="2026-08-20T23:00",
        end="2026-08-21T00:00",
        limit=50,
        offset=0,
    )
    assert final_hour["window"]["start"].startswith("2026-08-20T23:00")
    assert final_hour["window"]["end"].startswith("2026-08-21T00:00")


def test_hot_returns_all_shanghai_hour_buckets(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    conn = db.get_conn()
    source_id = db.get_or_create_source(conn, "hot-test", "rss")
    cur = conn.execute(
        """INSERT INTO news_items (source_id, dedup_key, title, published_at, market_tags, analysis_status)
           VALUES (?, ?, ?, ?, '[]', 'analyzed')""",
        (source_id, "hot", "hot", "2026-08-19T00:30:00+00:00"),
    )
    conn.execute(
        """INSERT INTO analyses
           (news_item_id, model, prompt_version, industry, impact, companies)
           VALUES (?, 'test', 'test', '银行', 'high', '[]')""",
        (cur.lastrowid,),
    )
    conn.commit()
    conn.close()

    result = api_routes.hot(date="2026-08-19")
    assert len(result["timeline"]) == 24
    assert result["timeline"][0]["label"] == "00:00"
    assert result["timeline"][8]["count"] == 1
    assert result["timeline"][23]["label"] == "23:00"
    assert sum(bucket["count"] for bucket in result["timeline"]) == 1


def test_evening_summary_window_is_today_afternoon_to_midnight():
    windows = api_routes._summary_windows()
    start, end, title = windows["evening"]
    assert title == "今日晚间总结"
    assert start.hour == 13 and end.hour == 0
    assert end - start == __import__("datetime").timedelta(hours=11)


def test_summary_schema_migration_preserves_legacy_rows(tmp_path):
    import sqlite3

    p = tmp_path / "legacy-summary.db"
    conn = sqlite3.connect(p)
    conn.executescript(
        """CREATE TABLE summaries (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('daily','intraday','company','industry')),
            period_start TEXT NOT NULL, period_end TEXT NOT NULL, group_key TEXT NOT NULL,
            group_name TEXT NOT NULL, content TEXT NOT NULL, model TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX idx_summaries_period ON summaries(kind, period_start DESC);
        CREATE TABLE summary_runs (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('daily','intraday')),
            period_start TEXT NOT NULL, period_end TEXT NOT NULL, group_name TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending','generating','success','failed')),
            error TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(kind, period_start, period_end)
        );
        CREATE INDEX idx_summary_runs_updated ON summary_runs(updated_at DESC);"""
    )
    conn.execute(
        "INSERT INTO summaries(kind, period_start, period_end, group_key, group_name, content) VALUES ('daily', 'a', 'b', 'all', '旧日报', '保留')"
    )
    conn.commit()
    conn.close()

    db.init_db(p)
    conn = db.get_conn(p)
    row = conn.execute("SELECT group_name, content FROM summaries WHERE kind='daily'").fetchone()
    summaries_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='summaries'").fetchone()[0]
    runs_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='summary_runs'").fetchone()[0]
    conn.close()
    assert dict(row) == {"group_name": "旧日报", "content": "保留"}
    assert "'evening'" in summaries_sql
    assert "'evening'" in runs_sql


def test_refresh_reports_partial_collector_failure(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.scheduler as scheduler

    results = [
        SimpleNamespace(name="ok", fetched=2, inserted=1, duplicates=1, errors=[]),
        SimpleNamespace(name="bad", fetched=0, inserted=0, duplicates=0, errors=["timeout"]),
    ]

    async def fake_collectors():
        return results

    monkeypatch.setattr(scheduler, "run_collectors_once", fake_collectors)
    from app.config import settings
    monkeypatch.setattr(settings.ai, "background_analysis", False)
    response = asyncio.run(api_routes.refresh_news())
    assert response["collection_status"] == "partial"
    assert response["collector_errors"] == [{"name": "bad", "errors": ["timeout"]}]
    assert response["inserted"] == 1


def test_collect_endpoint_does_not_start_analysis(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.scheduler as scheduler
    from app.config import settings

    results = [SimpleNamespace(name="ok", fetched=1, inserted=1, duplicates=0, errors=[])]

    async def fake_collectors():
        return results

    monkeypatch.setattr(scheduler, "run_collectors_once", fake_collectors)
    monkeypatch.setattr(settings.ai, "background_analysis", True)

    async def exercise():
        response = await api_routes.collect_news()
        duplicate = await api_routes.collect_news()
        assert response["analysis_started"] is False
        assert response["analysis_scope"] == "none"
        assert response["collection_started"] is True
        assert response["collection_running"] is True
        assert response["collection_status"] == "running"
        assert duplicate["collection_started"] is False
        await api_routes._collection_task

    asyncio.run(exercise())


def test_background_collection_publishes_completion(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.scheduler as scheduler

    results = [SimpleNamespace(name="ok", fetched=1, inserted=1, duplicates=0, errors=[])]

    async def fake_collectors():
        return results

    events = []
    monkeypatch.setattr(scheduler, "run_collectors_once", fake_collectors)
    monkeypatch.setattr(api_routes, "publish", lambda event, data: events.append((event, data)))

    async def exercise():
        await api_routes.collect_news()
        await api_routes._collection_task

    asyncio.run(exercise())
    assert events[-1][0] == "collection"
    assert events[-1][1]["inserted"] == 1
    assert events[-1][1]["collection_status"] == "success"


def test_scheduler_keeps_collector_exception_as_failed_source(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.scheduler as scheduler

    class Broken:
        name = "broken"

        async def run_once(self):
            raise RuntimeError("upstream down")

    monkeypatch.setattr(scheduler, "COLLECTORS", {"broken": Broken})
    result = asyncio.run(scheduler.run_collectors_once())
    assert len(result) == 1
    assert result[0].name == "broken"
    assert result[0].errors == ["upstream down"]


def test_summary_generation_preserves_specific_failure(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.analyzer.summarizer as summarizer

    async def fake_summary(start, end, kind, group_name):
        conn = db.get_conn()
        conn.execute(
            """UPDATE summary_runs SET status='failed', error='额度不足', updated_at=datetime('now')
               WHERE kind=?""",
            (kind,),
        )
        conn.commit()
        conn.close()
        return None

    monkeypatch.setattr(summarizer, "generate_daily_summary", fake_summary)
    result = asyncio.run(api_routes.generate_summaries(kind="daily"))
    assert result["items"][0]["status"] == "failed"
    assert result["items"][0]["error"] == "额度不足"

    runs = api_routes.summaries(kind="daily", limit=8)
    assert runs["runs"][0]["status"] == "failed"
    assert runs["runs"][0]["error"] == "额度不足"


def test_summary_without_ai_key_keeps_configuration_error(monkeypatch, tmp_path):
    _use_temp_db(monkeypatch, tmp_path)
    import app.analyzer.summarizer as summarizer

    monkeypatch.setattr(summarizer.settings.ai, "enabled", True)
    monkeypatch.setattr(summarizer.secrets, "chatanywhere_api_key", "")
    result = asyncio.run(
        summarizer.generate_daily_summary(
            *api_routes._summary_windows()["daily"][:2], "daily", "昨日财经总结"
        )
    )
    assert result is None
    conn = db.get_conn()
    row = conn.execute("SELECT status, error FROM summary_runs WHERE kind='daily'").fetchone()
    conn.close()
    assert row["status"] == "failed"
    assert row["error"] == "未配置 CHATANYWHERE_API_KEY"
