"""Google News RSS 采集器 — 按查询词抓取，覆盖中英文、港股/A股/美股主题。

接口：news.google.com/rss/search?q=<query>&hl=<lang>&gl=<region>&ceid=<ceid>
用 feedparser 解析。多查询间留间隔并节流。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import urllib.parse
from typing import Any

import feedparser
import httpx

from ..config import settings
from .base import BaseCollector, infer_market_tags, register
from ..text_utils import clean_text

logger = logging.getLogger(__name__)

SEARCH_URL = "https://news.google.com/rss/search"

# (查询, hl, gl, ceid) 四元组
DEFAULT_QUERIES = [
    ("财经", "zh-CN", "CN", "CN:zh-Hans"),
    ("港股 上市公司", "zh-CN", "CN", "CN:zh-Hans"),
    ("美股", "zh-CN", "CN", "CN:zh-Hans"),
    ("A股", "zh-CN", "CN", "CN:zh-Hans"),
    ("hong kong stock", "en-US", "US", "US:en"),
    ("us stocks market", "en-US", "US", "US:en"),
]


def _lang_of(hl: str) -> str:
    return "zh" if hl.lower().startswith("zh") else "en"


@register
class GoogleNewsCollector(BaseCollector):
    name = "google_news"
    kind = "rss"
    interval_seconds = settings.collectors.google_news.interval_seconds

    async def fetch(self, session: httpx.AsyncClient) -> list[dict[str, Any]]:
        queries: list[tuple[str, str, str, str]] = []
        for q in settings.collectors.google_news.queries:
            queries.append((q, "zh-CN", "CN", "CN:zh-Hans"))
            queries.append((q, "en-US", "US", "US:en"))

        # 如果开启按自选股查询，附加 ticker 查询（节流）
        if settings.collectors.google_news.per_stock_queries:
            for item in settings.watchlist:
                queries.append((item.symbol, "en-US", "US", "US:en"))

        queries = queries[: settings.collectors.google_news.max_queries_per_run]
        gap = settings.collectors.google_news.request_gap_seconds

        semaphore = asyncio.Semaphore(max(1, settings.collectors.google_news.query_concurrency))

        async def fetch_one(index: int, query: tuple[str, str, str, str]):
            async with semaphore:
                # Stagger starts slightly to avoid a burst while retaining parallelism.
                if gap and index:
                    await asyncio.sleep(gap * (index % max(1, settings.collectors.google_news.query_concurrency)) / max(1, settings.collectors.google_news.query_concurrency))
                try:
                    return await self._fetch_query(session, *query)
                except Exception as exc:
                    logger.debug("[google_news] 查询 %r 失败: %s", query[0], exc)
                    return None

        results = await asyncio.gather(*(fetch_one(i, query) for i, query in enumerate(queries)))
        failures = results.count(None)
        if failures:
            message = f"Google News 有 {failures}/{len(queries)} 个查询失败"
            logger.warning(message)
            if failures == len(queries):
                raise RuntimeError(message)
            self.fetch_errors = [message]
        return [item for batch in results if batch is not None for item in batch]

    async def _fetch_query(
        self, session: httpx.AsyncClient, q: str, hl: str, gl: str, ceid: str
    ) -> list[dict[str, Any]]:
        # Keep the upstream feed focused on recent stories. The shared
        # BaseCollector window remains authoritative for timezone boundaries.
        params = {"q": f"{q} when:3d", "hl": hl, "gl": gl, "ceid": ceid}
        url = f"{SEARCH_URL}?{urllib.parse.urlencode(params)}"
        resp = await session.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8",
            },
        )
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        if not feed.entries and not feed.version:
            raise ValueError("Google News 未返回有效的 RSS 内容")
        out: list[dict[str, Any]] = []
        for entry in feed.entries:
            published = getattr(entry, "published", None)
            published_at = None
            if published:
                try:
                    # feedparser 解析后是 struct_time
                    t = entry.published_parsed
                    published_at = dt.datetime(*t[:6], tzinfo=dt.timezone.utc).isoformat()
                except Exception:
                    published_at = None
            link = getattr(entry, "link", None)
            title = clean_text(getattr(entry, "title", "")) or ""
            summary = clean_text(getattr(entry, "summary", ""))
            tags = infer_market_tags(q, title, summary, link)
            if not tags:
                tags = ["US" if gl == "US" else "CN"]
            out.append(
                {
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source_url": link,
                    "author": getattr(entry, "source", {}).get("title") if isinstance(getattr(entry, "source", None), dict) else None,
                    "published_at": published_at,
                    "language": _lang_of(hl),
                    "market_tags": tags,
                    "raw": {"query": q, "guid": getattr(entry, "id", None)},
                }
            )
        return [i for i in out if i.get("title")]
