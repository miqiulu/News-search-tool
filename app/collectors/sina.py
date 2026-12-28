"""新浪财经滚动快讯采集器。

接口：feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516
返回 result.data[]，字段：title, url, intro, ctime(ms), media_name。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import httpx

from ..config import settings
from .base import BaseCollector, infer_market_tags, register
from ..text_utils import clean_text

API_URL = "https://feed.mix.sina.com.cn/api/roll/get"


@register
class SinaCollector(BaseCollector):
    name = "sina"
    kind = "flash"
    interval_seconds = settings.collectors.sina.interval_seconds

    async def fetch(self, session: httpx.AsyncClient) -> list[dict[str, Any]]:
        resp = await session.get(
            API_URL,
            params={
                "pageid": "153",
                "lid": "2516",  # 财经滚动
                "k": "",
                "num": settings.collectors.sina.num,
                "page": "1",
                "r": "0.1",  # 防缓存
            },
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                "Referer": "https://finance.sina.com.cn/",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        rows = ((payload.get("result") or {}).get("data")) or []
        items = [self._map_row(r) for r in rows]
        return [i for i in items if i]

    @staticmethod
    def _map_row(row: dict[str, Any]) -> dict[str, Any] | None:
        title = clean_text(row.get("title"))
        if not title:
            return None
        ctime_ms = row.get("ctime")
        published_at = None
        if ctime_ms:
            published_at = dt.datetime.fromtimestamp(
                int(ctime_ms), tz=dt.timezone.utc
            ).isoformat()
        summary = clean_text(row.get("intro"))
        tags = infer_market_tags(title, summary, row.get("url"))
        if not tags:
            tags = ["CN"]
        return {
            "title": title,
            "summary": summary,
            "url": row.get("url"),
            "source_url": row.get("url"),
            "author": row.get("media_name"),
            "published_at": published_at,
            "language": "zh",
            "market_tags": tags,
            "raw": {"sid": row.get("id")},
        }
