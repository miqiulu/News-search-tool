"""东方财富快讯/财经导读采集器。

接口：np-listapi.eastmoney.com/comm/web/getNewsByColumns
需带 req_trace 参数（任意值）；返回 list[summary, showTime(ms), code, ...]。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from typing import Any

import httpx

from ..config import settings
from .base import BaseCollector, infer_market_tags, register
from ..text_utils import clean_text

# 东方财富栏目：345=快讯, 348=财经导读
API_URL = "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
COLUMNS = {"flash": "345", "headline": "348"}


def _parse_show_time(value) -> str | None:
    """东方财富 showTime 可能是 unix 毫秒，也可能是已格式化字符串。"""
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(int(value) / 1000, tz=dt.timezone.utc).isoformat()
    if isinstance(value, str):
        s = value.strip()
        try:
            # 'YYYY-MM-DD HH:MM:SS'（本地时间，视为 Asia/Shanghai）
            local = dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
            tz_sh = dt.timezone(dt.timedelta(hours=8))
            return local.replace(tzinfo=tz_sh).astimezone(dt.timezone.utc).isoformat()
        except ValueError:
            try:
                return dt.datetime.fromtimestamp(int(s) / 1000, tz=dt.timezone.utc).isoformat()
            except ValueError:
                return None
    return None


@register
class EastmoneyCollector(BaseCollector):
    name = "eastmoney"
    kind = "flash"
    interval_seconds = settings.collectors.eastmoney.interval_seconds

    async def fetch(self, session: httpx.AsyncClient) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for col_name, col_id in COLUMNS.items():
            resp = await session.get(
                API_URL,
                params={
                    "client": "web",
                    "biz": "web_news_col",
                    "column": col_id,
                    "pageSize": settings.collectors.eastmoney.page_size,
                    "req_trace": uuid.uuid4().hex[:16],
                },
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                    "Referer": "https://finance.eastmoney.com/",
                },
            )
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            for row in data.get("list") or []:
                item = self._map_row(row, col_name)
                if item:
                    items.append(item)
            await asyncio.sleep(0.5)  # 栏目间礼貌间隔
        return items

    @staticmethod
    def _map_row(row: dict[str, Any], col_name: str) -> dict[str, Any] | None:
        title = clean_text(row.get("title") or row.get("summary"))
        if not title:
            return None
        show_time = row.get("showTime")
        published_at = None
        if show_time is not None:
            published_at = _parse_show_time(show_time)
        code = row.get("code") or ""
        url = row.get("url")
        if not url and code:
            url = f"https://finance.eastmoney.com/a/{code}.html"
        summary = clean_text(row.get("summary"))
        tags = infer_market_tags(title, summary, url)
        if not tags:
            tags = ["CN"]
        return {
            "title": title,
            "summary": summary,
            "url": url,
            "source_url": url,
            "author": row.get("author"),
            "published_at": published_at,
            "language": "zh",
            "market_tags": tags,
            "raw": {"column": col_name, "code": code},
        }
