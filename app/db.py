"""SQLite 连接与 schema。WAL 模式，busy_timeout 防并发锁。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .config import db_path

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL,                 -- 'flash' | 'rss' | 'api'
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS companies (
    id             INTEGER PRIMARY KEY,
    name_zh        TEXT,
    name_en        TEXT,
    primary_market TEXT,                       -- 'HK' | 'CN' | 'US'
    industry       TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (name_zh, name_en)
);

CREATE TABLE IF NOT EXISTS tickers (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    market      TEXT NOT NULL CHECK (market IN ('HK','CN','US')),
    symbol      TEXT NOT NULL,
    exchange    TEXT NOT NULL,
    name        TEXT,
    is_active   INTEGER NOT NULL DEFAULT 1,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (market, symbol)
);

CREATE TABLE IF NOT EXISTS company_aliases (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    alias       TEXT NOT NULL UNIQUE,
    alias_type  TEXT NOT NULL DEFAULT 'name',  -- 'name' | 'ticker'
    lang        TEXT NOT NULL DEFAULT 'zh'
);
CREATE INDEX IF NOT EXISTS idx_aliases_company ON company_aliases(company_id);

CREATE TABLE IF NOT EXISTS news_items (
    id              INTEGER PRIMARY KEY,
    source_id       INTEGER NOT NULL REFERENCES sources(id),
    dedup_key       TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    summary         TEXT,
    url             TEXT,
    source_url      TEXT,
    author          TEXT,
    published_at    TEXT,
    collected_at    TEXT NOT NULL DEFAULT (datetime('now')),
    market_tags     TEXT,                       -- JSON list: ['HK','CN','US']
    language        TEXT NOT NULL DEFAULT 'zh',
    raw             TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'pending'
                   CHECK (analysis_status IN ('pending','queued','analyzed','failed')),
    analysis_error  TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_news_published ON news_items(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_status   ON news_items(analysis_status, collected_at);
CREATE INDEX IF NOT EXISTS idx_news_source   ON news_items(source_id, published_at DESC);

-- 去重新闻跨来源出现记录，用于热门排序
CREATE TABLE IF NOT EXISTS news_sources (
    news_item_id  INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    source_id     INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    first_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at  TEXT NOT NULL DEFAULT (datetime('now')),
    hit_count     INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (news_item_id, source_id)
);
CREATE INDEX IF NOT EXISTS idx_news_sources_news ON news_sources(news_item_id);

CREATE TABLE IF NOT EXISTS analyses (
    id                  INTEGER PRIMARY KEY,
    news_item_id        INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    model               TEXT NOT NULL,
    prompt_version      TEXT NOT NULL,
    industry            TEXT,
    secondary_industries TEXT,
    sentiment           TEXT CHECK (sentiment IN ('positive','neutral','negative','mixed')),
    sentiment_score     INTEGER,
    impact              TEXT CHECK (impact IN ('high','medium','low','none')),
    summary_zh          TEXT,
    headline_impact     TEXT,
    companies           TEXT,                    -- JSON array
    raw_json            TEXT,
    input_tokens        INTEGER,
    output_tokens       INTEGER,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (news_item_id)
);
CREATE INDEX IF NOT EXISTS idx_analyses_industry ON analyses(industry);
CREATE INDEX IF NOT EXISTS idx_analyses_sentiment ON analyses(sentiment, impact);

CREATE TABLE IF NOT EXISTS news_companies (
    news_item_id    INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    company_id      INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    ticker_id       INTEGER REFERENCES tickers(id) ON DELETE SET NULL,
    relevance       INTEGER NOT NULL DEFAULT 1,
    is_primary      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (news_item_id, company_id)
);
CREATE INDEX IF NOT EXISTS idx_nc_company ON news_companies(company_id, news_item_id);

CREATE TABLE IF NOT EXISTS news_industries (
    news_item_id    INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    industry        TEXT NOT NULL,
    weight          REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (news_item_id, industry)
);
CREATE INDEX IF NOT EXISTS idx_ni_industry ON news_industries(industry, news_item_id);

CREATE TABLE IF NOT EXISTS watchlist (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    ticker_id   INTEGER REFERENCES tickers(id) ON DELETE CASCADE,
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (company_id IS NOT NULL OR ticker_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS summaries (
    id           INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('daily','intraday','evening','company','industry')),
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    group_key    TEXT NOT NULL,
    group_name   TEXT NOT NULL,
    content      TEXT NOT NULL,
    model        TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_summaries_period ON summaries(kind, period_start DESC);

CREATE TABLE IF NOT EXISTS summary_runs (
    id           INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('daily','intraday','evening')),
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    group_name   TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('pending','generating','success','failed')),
    error        TEXT,
    updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(kind, period_start, period_end)
);
CREATE INDEX IF NOT EXISTS idx_summary_runs_updated ON summary_runs(updated_at DESC);

CREATE TABLE IF NOT EXISTS collector_state (
    source_id   INTEGER PRIMARY KEY REFERENCES sources(id),
    last_poll   TEXT,
    last_key    TEXT,
    last_count  INTEGER,
    error       TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS notifications (
    id            INTEGER PRIMARY KEY,
    channel       TEXT NOT NULL,
    news_item_id  INTEGER REFERENCES news_items(id) ON DELETE CASCADE,
    company_id    INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    trigger_reason TEXT NOT NULL,
    title         TEXT NOT NULL,
    body          TEXT,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','sent','failed','skipped')),
    error         TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    sent_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_notif_news ON notifications(news_item_id, status);
"""


def get_conn(path: Path | None = None) -> sqlite3.Connection:
    p = path or db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 15000;")
    return conn


def init_db(path: Path | None = None) -> None:
    conn = get_conn(path)
    try:
        conn.executescript(SCHEMA)
        _migrate_summary_kind_constraints(conn)
        _migrate_existing_data(conn)
        _prune_old_news(conn)
        conn.commit()
    finally:
        conn.close()


def _prune_old_news(conn: sqlite3.Connection) -> int:
    from .date_utils import retention_start, utc_sql

    cutoff = utc_sql(retention_start())
    cur = conn.execute(
        "DELETE FROM news_items WHERE datetime(COALESCE(published_at, collected_at)) < datetime(?)",
        (cutoff,),
    )
    return cur.rowcount


def prune_old_news(path: Path | None = None) -> int:
    """Delete news older than the previous calendar month's first day."""
    conn = get_conn(path)
    try:
        count = _prune_old_news(conn)
        conn.commit()
        return count
    finally:
        conn.close()


def _migrate_summary_kind_constraints(conn: sqlite3.Connection) -> None:
    """Rebuild legacy summary tables whose SQLite CHECK omits evening."""
    def table_sql(name: str) -> str:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        return (row["sql"] if row else "") or ""

    summaries_sql = table_sql("summaries")
    if summaries_sql and "'evening'" not in summaries_sql:
        conn.execute("DROP INDEX IF EXISTS idx_summaries_period")
        conn.execute("ALTER TABLE summaries RENAME TO summaries_legacy")
        conn.execute(
            """CREATE TABLE summaries (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK (kind IN ('daily','intraday','evening','company','industry')),
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                group_key TEXT NOT NULL,
                group_name TEXT NOT NULL,
                content TEXT NOT NULL,
                model TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )"""
        )
        conn.execute(
            """INSERT INTO summaries
               (id, kind, period_start, period_end, group_key, group_name, content, model, created_at)
               SELECT id, kind, period_start, period_end, group_key, group_name, content, model, created_at
               FROM summaries_legacy"""
        )
        conn.execute("DROP TABLE summaries_legacy")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_summaries_period ON summaries(kind, period_start DESC)")

    runs_sql = table_sql("summary_runs")
    if runs_sql and "'evening'" not in runs_sql:
        conn.execute("DROP INDEX IF EXISTS idx_summary_runs_updated")
        conn.execute("ALTER TABLE summary_runs RENAME TO summary_runs_legacy")
        conn.execute(
            """CREATE TABLE summary_runs (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK (kind IN ('daily','intraday','evening')),
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                group_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','generating','success','failed')),
                error TEXT,
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(kind, period_start, period_end)
            )"""
        )
        conn.execute(
            """INSERT INTO summary_runs
               (id, kind, period_start, period_end, group_name, status, error, updated_at)
               SELECT id, kind, period_start, period_end, group_name, status, error, updated_at
               FROM summary_runs_legacy"""
        )
        conn.execute("DROP TABLE summary_runs_legacy")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_summary_runs_updated ON summary_runs(updated_at DESC)")


def _migrate_existing_data(conn: sqlite3.Connection) -> None:
    """Backfill source links and clean text for databases created by older versions."""
    from .text_utils import clean_text, infer_market_tags

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(news_items)").fetchall()}
    if "analysis_error" not in columns:
        conn.execute("ALTER TABLE news_items ADD COLUMN analysis_error TEXT")

    conn.execute(
        """INSERT OR IGNORE INTO summary_runs
           (kind, period_start, period_end, group_name, status, updated_at)
           SELECT kind, period_start, period_end, group_name, 'success', created_at
           FROM summaries WHERE kind IN ('daily', 'intraday', 'evening')"""
    )

    conn.execute(
        """INSERT OR IGNORE INTO news_sources
           (news_item_id, source_id, first_seen_at, last_seen_at, hit_count)
           SELECT id, source_id, COALESCE(created_at, datetime('now')),
                  COALESCE(collected_at, datetime('now')), 1
           FROM news_items"""
    )
    rows = conn.execute(
        """SELECT n.id, n.title, n.summary, n.url, n.market_tags, s.name AS source
           FROM news_items n JOIN sources s ON s.id = n.source_id"""
    ).fetchall()
    for row in rows:
        title = clean_text(row["title"]) or row["title"]
        summary = clean_text(row["summary"])
        try:
            tags = json.loads(row["market_tags"] or "[]") if row["market_tags"] else []
            if not isinstance(tags, list):
                tags = []
        except (TypeError, json.JSONDecodeError):
            tags = []
        original_tags = list(tags)
        inferred = infer_market_tags(title, summary, row["url"], row["source"])
        if not inferred and row["source"] in ("eastmoney", "sina"):
            inferred = ["CN"]
        for tag in inferred:
            if tag not in tags:
                tags.append(tag)
        if title != row["title"] or summary != row["summary"] or tags != original_tags:
            conn.execute(
                "UPDATE news_items SET title = ?, summary = ?, market_tags = ? WHERE id = ?",
                (title, summary, json.dumps(tags, ensure_ascii=False), row["id"]),
            )


def get_or_create_source(conn: sqlite3.Connection, name: str, kind: str) -> int:
    row = conn.execute("SELECT id FROM sources WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO sources (name, kind) VALUES (?, ?)", (name, kind)
    )
    return cur.lastrowid
