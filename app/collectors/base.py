"""采集器抽象基类 + 注册表 + 去重入库。

每个采集器实现 fetch()，返回规范化 item 字典列表：
    {
        "title": str,
        "summary": str | None,
        "url": str | None,          # 规范化 URL
        "source_url": str | None,   # 原始 URL
        "author": str | None,
        "published_at": str | None, # ISO8601 UTC，无法验证时间时跳过
        "language": "zh" | "en",
        "market_tags": list[str],   # ['HK','CN','US'] 启发式
        "raw": dict | None,
    }
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import re
import sqlite3
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from .. import db
from ..text_utils import clean_text, infer_market_tags

logger = logging.getLogger(__name__)

# 源内可注册集合，子类通过 @register 装饰器登记
COLLECTORS: dict[str, type["BaseCollector"]] = {}


def register(cls: type["BaseCollector"]) -> type["BaseCollector"]:
    COLLECTORS[cls.name] = cls
    return cls


@dataclass
class CollectResult:
    name: str
    fetched: int = 0
    inserted: int = 0
    duplicates: int = 0
    skipped_old: int = 0
    errors: list[str] = field(default_factory=list)
    skipped_undated: int = 0


def collection_outcome(results: list[CollectResult]) -> str:
    """Use the same result for scheduled and manual collection, including duplicates."""
    if not results:
        return "disabled"
    if not any(item.errors for item in results):
        return "success"
    if all(item.errors and not item.fetched for item in results):
        return "failed"
    return "partial"


def normalize_title(title: str) -> str:
    """去掉空白/标点/大小写差异，用于跨源去重键。"""
    # NFKC also normalizes full-width forms and removes the invisible
    # differences commonly introduced by RSS/XML decoding.
    title = unicodedata.normalize("NFKC", title or "")
    title = re.sub(r"[\u200b-\u200f\ufeff]", "", title)
    s = re.sub(r"[\s　\-—_—·・，,。.．!！?？:：;；\"'“”‘’()（）\[\]【】《》<>]+", "", title)
    return s.lower()


def dedup_key_for(title: str, published_at: str | None) -> str:
    """跨源去重键：规范化标题 + UTC 日期桶。"""
    day = (published_at or "")[:10]
    return hashlib.sha256(f"{normalize_title(title)}|{day}".encode()).hexdigest()


class BaseCollector(ABC):
    name: str = "base"
    kind: str = "api"
    interval_seconds: int = 300
    timeout: float = 15.0
    retries: int = 2
    _backoff_until: float = 0.0  # 断路截止时间戳（unix）

    @abstractmethod
    async def fetch(self, session: httpx.AsyncClient) -> list[dict[str, Any]]:
        """抓取并返回规范化 items。实现方应自行限速。"""

    # ----- 公共抓取流程 -----

    async def run_once(self) -> CollectResult:
        self.fetch_errors: list[str] = []
        result = CollectResult(name=self.name)

        if time.time() < self._backoff_until:
            logger.info("[%s] 断路中，跳过本轮", self.name)
            return result

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as session:
                items = await self.fetch(session)
            result.errors.extend(self.fetch_errors)
        except Exception as exc:  # 网络/解析错误统一兜底
            result.errors.append(str(exc))
            logger.warning("[%s] 抓取失败: %s", self.name, exc)
            self._schedule_backoff()
            return result

        self._backoff_until = 0.0
        result.fetched = len(items)
        if not items:
            return result

        # Sources often return a rolling feed containing older entries. Apply
        # one authoritative Shanghai-calendar window before persistence so all
        # collectors behave consistently, then process newest entries first.
        from ..date_utils import local_tz, recent_three_day_bounds

        now = dt.datetime.now(local_tz())
        window_start, window_end = recent_three_day_bounds(now)
        accepted: list[dict[str, Any]] = []
        for item in items:
            raw_published = item.get("published_at")
            # A publication date is required to enforce the recent-news window.
            # Record missing/invalid times separately from dated but stale stories.
            try:
                item_time = dt.datetime.fromisoformat(str(raw_published or "").replace("Z", "+00:00"))
                if item_time.tzinfo is None:
                    item_time = item_time.replace(tzinfo=dt.timezone.utc)
                item_time = item_time.astimezone(local_tz())
            except (ValueError, OverflowError):
                result.skipped_undated += 1
                continue
            if not (window_start <= item_time < window_end):
                result.skipped_old += 1
                continue
            item["_collection_time"] = item_time
            accepted.append(item)

        accepted.sort(key=lambda item: item.get("_collection_time", now), reverse=True)
        for item in accepted:
            item.pop("_collection_time", None)
        items = accepted
        if not items:
            return result

        try:
            conn = db.get_conn()
            try:
                source_id = db.get_or_create_source(conn, self.name, self.kind)
                for item in items:
                    try:
                        ok = self._insert_one(conn, source_id, item)
                        if ok is True:
                            result.inserted += 1
                        elif ok is False:
                            result.duplicates += 1
                    except sqlite3.IntegrityError:
                        result.duplicates += 1
                    except Exception as exc:
                        result.errors.append(f"insert: {exc}")
                # 更新采集状态
                conn.execute(
                    """INSERT INTO collector_state (source_id, last_poll, last_count, updated_at)
                       VALUES (?, datetime('now'), ?, datetime('now'))
                       ON CONFLICT(source_id) DO UPDATE SET
                         last_poll=excluded.last_poll,
                         last_count=excluded.last_count,
                         error=NULL,
                         updated_at=excluded.updated_at""",
                    (source_id, result.inserted),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:
            result.errors.append(f"db: {exc}")
            logger.error("[%s] 入库失败: %s", self.name, exc)

        # 通知前端有新的新闻
        if result.inserted:
            from ..api import publish

            publish("news", {"source": self.name, "count": result.inserted})

        return result

    def _insert_one(self, conn: sqlite3.Connection, source_id: int, item: dict[str, Any]) -> bool | None:
        """返回 True=新插入, False=重复, None=无去重键跳过。"""
        title = clean_text(item.get("title")) or ""
        if not title:
            return None
        published_at = item.get("published_at")
        # 采集器返回的旧 RSS 条目不应绕过两个月保留窗口重新入库。
        if published_at:
            from ..date_utils import retention_start
            from datetime import datetime, timezone

            try:
                published = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                if published < retention_start().astimezone(timezone.utc):
                    return None
            except (TypeError, ValueError):
                # 无法解析的时间按原有流程处理，避免丢失可用新闻。
                pass
        key = dedup_key_for(title, published_at)
        if key is None:
            return None

        # 去重：dedup_key 或 URL host+path
        cur = conn.execute(
            "SELECT id FROM news_items WHERE dedup_key = ?", (key,)
        )
        existing = cur.fetchone()
        if existing:
            self._record_source_hit(conn, existing["id"], source_id)
            return False

        # Older databases may contain a stale dedup_key because their title was
        # cleaned after insertion. Compare the normalized title as a second
        # guard so those rows cannot be extracted again. Keep the date boundary
        # to avoid suppressing legitimate same-title updates on another day.
        normalized = normalize_title(title)
        published_day = str(published_at or "")[:10]
        url = item.get("url")
        if url:
            # Feeds can revise a title or timestamp while keeping the article
            # URL. Treat an exact URL match as the same story as well.
            existing_url = conn.execute(
                "SELECT id FROM news_items WHERE url = ? LIMIT 1", (url,)
            ).fetchone()
            if existing_url:
                self._record_source_hit(conn, existing_url["id"], source_id)
                return False
        if normalized and published_day:
            candidates = conn.execute(
                """SELECT id, title FROM news_items
                   WHERE substr(COALESCE(published_at, collected_at), 1, 10) = ?""",
                (published_day,),
            ).fetchall()
            for candidate in candidates:
                if normalize_title(candidate["title"]) == normalized:
                    self._record_source_hit(conn, candidate["id"], source_id)
                    return False
        import json

        conn.execute(
            """INSERT INTO news_items
               (source_id, dedup_key, title, summary, url, source_url, author,
                published_at, market_tags, language, raw)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                source_id,
                key,
                title,
                clean_text(item.get("summary")),
                url,
                item.get("source_url"),
                item.get("author"),
                published_at,
                json.dumps(item.get("market_tags") or [], ensure_ascii=False),
                item.get("language") or "zh",
                json.dumps(item.get("raw"), ensure_ascii=False) if item.get("raw") else None,
            ),
        )
        self._record_source_hit(conn, conn.execute("SELECT last_insert_rowid()").fetchone()[0], source_id)
        return True

    @staticmethod
    def _record_source_hit(conn: sqlite3.Connection, news_item_id: int, source_id: int) -> None:
        conn.execute(
            """INSERT INTO news_sources (news_item_id, source_id)
               VALUES (?, ?)
               ON CONFLICT(news_item_id, source_id) DO UPDATE SET
                 last_seen_at = datetime('now'), hit_count = hit_count + 1""",
            (news_item_id, source_id),
        )

    def _schedule_backoff(self) -> None:
        """连续失败时指数退避；这里简化为退到最大间隔。"""
        self._backoff_until = time.time() + max(60, self.interval_seconds * 2)
