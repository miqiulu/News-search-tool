"""REST API + SSE 实时事件流。"""
from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import json
import logging
from collections import defaultdict
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from .. import db
from ..analyzer.client import background_analysis_mode
from ..analyzer.worker import analysis_running, start_background_analysis
from ..collectors.base import collection_outcome
from ..date_utils import (
    date_sql_bounds,
    day_bounds,
    local_now,
    month_bounds,
    month_sql_bounds,
    parse_local_datetime,
    retention_start,
    utc_sql,
)
from ..models import AdminLoginIn, WatchlistItemIn

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

# ---- SSE 事件发布/订阅 ----
_subs: set[asyncio.Queue] = set()
_refresh_lock = asyncio.Lock()
_collection_task: asyncio.Task | None = None


def publish(event: str, data: dict) -> None:
    """采集器/分析器完成时调用，推送新事件给所有已连接客户端。"""
    payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
    for q in list(_subs):
        try:
            q.put_nowait(payload)
        except Exception:
            pass


def _parse_market_tags(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _parse_analysis_row(row) -> dict | None:
    if row is None or row["analysis_id"] is None:
        return None
    try:
        sec = json.loads(row["secondary_industries"]) if row["secondary_industries"] else []
    except Exception:
        sec = []
    try:
        companies = json.loads(row["companies"]) if row["companies"] else []
    except Exception:
        companies = []
    return {
        "industry": row["industry"],
        "secondary_industries": sec,
        "sentiment": row["sentiment"],
        "sentiment_score": row["sentiment_score"],
        "impact": row["impact"],
        "summary_zh": row["summary_zh"],
        "headline_impact": row["headline_impact"],
        "companies": companies,
        "market_tags": _parse_market_tags(row["market_tags"]) if "market_tags" in row.keys() else [],
    }


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/admin/login")
def admin_login(payload: AdminLoginIn, response: Response) -> dict:
    from ..config import secrets

    configured = secrets.admin_password.strip()
    if not configured or not payload.password or not hmac.compare_digest(payload.password, configured):
        raise HTTPException(401, "管理员口令错误")
    response.set_cookie(
        "news_tool_admin",
        configured,
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        secure=False,
        samesite="lax",
    )
    return {"authenticated": True}


@router.get("/collect/status")
def collect_status() -> dict:
    from ..config import secrets, settings
    from ..scheduler import auto_collection_running, auto_collection_sources

    pending, pending_today = _pending_counts()
    running = auto_collection_running() or _collection_running()
    return {
        "collection_running": running,
        "auto_running": auto_collection_running(),
        "auto_sources": auto_collection_sources() if auto_collection_running() else [],
        "collection_status": "running" if running else "idle",
        "analysis_mode": background_analysis_mode(),
        "summary_configured": settings.ai.enabled and bool(secrets.chatanywhere_api_key.strip()),
        "analysis_running": analysis_running(),
        "pending": pending,
        "pending_today": pending_today,
    }


@router.post("/analyze")
async def trigger_analyze():
    from ..config import settings

    if not settings.ai.enabled:
        return {"processed": 0, "note": "ai.enabled=false"}
    started = start_background_analysis() if settings.ai.background_analysis else False
    return {"processed": 0, "analysis_started": started}


def _collection_payload(
    results: list,
    *,
    analysis_started: bool = False,
    analysis_scope: str | None = None,
    collection_started: bool = False,
    collection_running: bool = False,
    collection_status: str | None = None,
) -> dict:
    """Build a stable collection response shared by automatic and manual fetches."""
    conn = db.get_conn()
    try:
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM news_items WHERE analysis_status = 'pending'"
        ).fetchone()["n"]
        today_start, today_end = date_sql_bounds(local_now().date().isoformat())
        pending_today = conn.execute(
            """SELECT COUNT(*) AS n FROM news_items
               WHERE analysis_status = 'pending'
                 AND datetime(COALESCE(published_at, collected_at)) >= datetime(?)
                 AND datetime(COALESCE(published_at, collected_at)) < datetime(?)""",
            (today_start, today_end),
        ).fetchone()["n"]
    finally:
        conn.close()
    source_rows = [
        {
            "name": r.name,
            "fetched": r.fetched,
            "inserted": r.inserted,
            "duplicates": r.duplicates,
            "skipped_old": getattr(r, "skipped_old", 0),
            "skipped_undated": getattr(r, "skipped_undated", 0),
            "errors": r.errors,
        }
        for r in results
    ]
    collector_errors = [
        {"name": row["name"], "errors": row["errors"]}
        for row in source_rows
        if row["errors"]
    ]
    if collection_status is None:
        collection_status = collection_outcome(results)
    return {
        "fetched": sum(r.fetched for r in results),
        "inserted": sum(r.inserted for r in results),
        "duplicates": sum(r.duplicates for r in results),
        "skipped_old": sum(getattr(r, "skipped_old", 0) for r in results),
        "skipped_undated": sum(getattr(r, "skipped_undated", 0) for r in results),
        "analysis_started": analysis_started,
        "analysis_running": analysis_running(),
        "pending": pending,
        "pending_today": pending_today,
        "analysis_scope": analysis_scope,
        "collection_status": collection_status,
        "collection_started": collection_started,
        "collection_running": collection_running,
        "collector_errors": collector_errors,
        "sources": source_rows,
    }


def _pending_counts() -> tuple[int, int]:
    conn = db.get_conn()
    try:
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM news_items WHERE analysis_status = 'pending'"
        ).fetchone()["n"]
        today_start, today_end = date_sql_bounds(local_now().date().isoformat())
        pending_today = conn.execute(
            """SELECT COUNT(*) AS n FROM news_items
               WHERE analysis_status = 'pending'
                 AND datetime(COALESCE(published_at, collected_at)) >= datetime(?)
                 AND datetime(COALESCE(published_at, collected_at)) < datetime(?)""",
            (today_start, today_end),
        ).fetchone()["n"]
        return pending, pending_today
    finally:
        conn.close()


def _collection_running() -> bool:
    return _collection_task is not None and not _collection_task.done()


async def _run_collection() -> dict:
    from ..scheduler import run_collectors_once
    from ..collectors import CollectResult

    try:
        async with _refresh_lock:
            results = await run_collectors_once()
    except Exception as exc:
        logger.exception("后台采集异常")
        results = [CollectResult(name="collection", errors=[str(exc)])]
    payload = _collection_payload(results, analysis_scope="none")
    publish("collection", payload)
    return payload


def _start_collection() -> bool:
    global _collection_task
    if _collection_running():
        return False
    _collection_task = asyncio.create_task(_run_collection(), name="news-collection")
    return True


async def _collect_for_refresh() -> dict:
    if _collection_running():
        return await _collection_task
    return await _run_collection()


@router.post("/collect")
async def collect_news():
    """Return automatic collection status; keep one-shot fallback for non-scheduled use."""
    from ..scheduler import auto_collection_running, auto_collection_sources

    auto_running = auto_collection_running()
    started = False if auto_running else _start_collection()
    pending, pending_today = _pending_counts()
    return {
        "fetched": 0,
        "inserted": 0,
        "duplicates": 0,
        "skipped_old": 0,
        "skipped_undated": 0,
        "analysis_started": False,
        "analysis_running": analysis_running(),
        "pending": pending,
        "pending_today": pending_today,
        "analysis_scope": "none",
        "collection_started": started,
        "collection_running": _collection_running() or auto_running,
        "auto_running": auto_running,
        "auto_sources": auto_collection_sources() if auto_running else [],
        "collection_status": "running" if (_collection_running() or auto_running) else "success",
        "collector_errors": [],
        "sources": [],
    }


@router.post("/refresh")
async def refresh_news():
    """手动执行一轮采集，然后启动 today-first 后台分析。"""
    from ..config import settings

    payload = await _collect_for_refresh()
    started = start_background_analysis(today_first=True, include_failed=True) if settings.ai.background_analysis else False
    payload["analysis_started"] = started
    payload["analysis_running"] = analysis_running()
    payload["analysis_scope"] = "today-first" if started else "none"
    payload["analysis_mode"] = background_analysis_mode()
    return payload


@router.get("/news")
def list_news(
    market: str | None = None,
    industry: str | None = None,
    company_id: int | None = None,
    q: str | None = None,
    impact: str | None = None,
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    sort: Literal["popular", "impact", "recent"] = "recent",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    conn = db.get_conn()
    try:
        where, params = [], []
        if date:
            try:
                date_start, date_end = date_sql_bounds(date)
            except ValueError as exc:
                raise HTTPException(400, "date must be YYYY-MM-DD") from exc
            where.append(
                "datetime(COALESCE(ni.published_at, ni.collected_at)) >= datetime(?)"
            )
            params.append(date_start)
            where.append(
                "datetime(COALESCE(ni.published_at, ni.collected_at)) < datetime(?)"
            )
            params.append(date_end)
        if bool(start) != bool(end):
            raise HTTPException(400, "start and end must be provided together")
        window = None
        if start and end:
            try:
                local_start = parse_local_datetime(start)
                local_end = parse_local_datetime(end)
            except ValueError as exc:
                raise HTTPException(400, "start/end must be ISO datetime") from exc
            if local_end <= local_start:
                raise HTTPException(400, "end must be after start")
            # The final Shanghai hour is [23:00, next-day 00:00); accept this
            # exact boundary while rejecting longer cross-date windows.
            crosses_midnight = local_start.date() != local_end.date()
            is_last_hour = (
                local_start.hour == 23
                and local_start.minute == 0
                and local_start.second == 0
                and local_start.microsecond == 0
                and local_end == local_start.replace(
                    hour=0, minute=0, second=0, microsecond=0
                ) + dt.timedelta(days=1)
            )
            if crosses_midnight and not is_last_hour:
                raise HTTPException(400, "time window must stay within one date")
            if date:
                day_start, day_end = day_bounds(date)
                if local_start < day_start or local_end > day_end:
                    raise HTTPException(400, "time window must stay within date")
                # Replace the date predicate with the more precise window.
                where = []
                params = []
            window = (utc_sql(local_start), utc_sql(local_end))
            where.append("datetime(COALESCE(ni.published_at, ni.collected_at)) >= datetime(?)")
            params.append(window[0])
            where.append("datetime(COALESCE(ni.published_at, ni.collected_at)) < datetime(?)")
            params.append(window[1])
        if market:
            where.append("ni.market_tags LIKE ?")
            params.append(f'%"{market}"%')
        if industry:
            if industry == "待分析":
                where.append("(a.id IS NULL OR ni.analysis_status IN ('pending','queued','failed'))")
            else:
                where.append(
                    """EXISTS (SELECT 1 FROM news_industries ni2
                              WHERE ni2.news_item_id = ni.id AND ni2.industry = ?)"""
                )
                params.append(industry)
        if company_id:
            where.append(
                """EXISTS (SELECT 1 FROM news_companies nc
                          WHERE nc.news_item_id = ni.id AND nc.company_id = ?)"""
            )
            params.append(company_id)
        if impact:
            where.append("a.impact = ?")
            params.append(impact)
        if q:
            # Readers search for literal percentages and symbols such as 10% and A_B.
            literal = q.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            where.append("(ni.title LIKE ? ESCAPE '!' OR ni.summary LIKE ? ESCAPE '!')")
            params.extend([f"%{literal}%", f"%{literal}%"])

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        order_sql = {
            "recent": "julianday(COALESCE(ni.published_at, ni.collected_at)) DESC",
            "impact": "CASE a.impact WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END DESC, julianday(COALESCE(ni.published_at, ni.collected_at)) DESC",
            "popular": "COALESCE((SELECT COUNT(*) FROM news_sources ns WHERE ns.news_item_id = ni.id), 1) DESC, CASE a.impact WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END DESC, julianday(COALESCE(ni.published_at, ni.collected_at)) DESC",
        }[sort]
        sql = f"""
            SELECT ni.id, s.name AS source, ni.title, ni.summary, ni.url,
                   ni.published_at, ni.market_tags, ni.language, ni.analysis_status, ni.analysis_error,
                   (SELECT COUNT(*) FROM news_sources ns WHERE ns.news_item_id = ni.id) AS source_count,
                   a.id AS analysis_id, a.industry, a.secondary_industries, a.sentiment,
                   a.sentiment_score, a.impact, a.summary_zh, a.headline_impact
                   , a.companies
            FROM news_items ni
            LEFT JOIN sources s ON s.id = ni.source_id
            LEFT JOIN analyses a ON a.news_item_id = ni.id
            {where_sql}
            ORDER BY {order_sql}, ni.id DESC
            LIMIT ? OFFSET ?
        """
        total_count = conn.execute(
            f"""SELECT COUNT(*) AS n
                FROM news_items ni
                LEFT JOIN analyses a ON a.news_item_id = ni.id
                {where_sql}""",
            params,
        ).fetchone()["n"]
        rows = conn.execute(sql, (*params, limit, offset)).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "source": r["source"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "url": r["url"],
                    "published_at": r["published_at"],
                    "market_tags": _parse_market_tags(r["market_tags"]),
                    "language": r["language"],
                    "analysis_status": r["analysis_status"],
                    "analysis_error": r["analysis_error"],
                    "source_count": r["source_count"] or 1,
                    "analysis": _parse_analysis_row(r),
                }
            )
        return {
            "items": out, "total": total_count, "offset": offset, "limit": limit,
            "date": date, "start": start, "end": end,
            "window": (
                {
                    "start": local_start.isoformat(),
                    "end": local_end.isoformat(),
                }
                if window
                else None
            ),
        }
    finally:
        conn.close()


@router.get("/news/{item_id}")
def news_detail(item_id: int):
    conn = db.get_conn()
    try:
        row = conn.execute(
            """SELECT ni.*, s.name AS source, a.*, a.id AS analysis_id,
                      (SELECT group_concat(c2.name_zh) FROM news_companies nc2
                       JOIN companies c2 ON c2.id = nc2.company_id
                       WHERE nc2.news_item_id = ni.id) AS companies_names
               FROM news_items ni
               LEFT JOIN sources s ON s.id = ni.source_id
               LEFT JOIN analyses a ON a.news_item_id = ni.id
               WHERE ni.id = ?""",
            (item_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "news not found")
        d = dict(row)
        d["market_tags"] = _parse_market_tags(d.get("market_tags"))
        d["analysis"] = _parse_analysis_row(d)
        for k in (
            "industry", "secondary_industries", "sentiment", "sentiment_score",
            "impact", "summary_zh", "headline_impact",
        ):
            d.pop(k, None)
        d.pop("model", None)
        d.pop("prompt_version", None)
        d.pop("raw_json", None)
        d.pop("analysis_id", None)
        d.pop("companies", None)
        d.pop("input_tokens", None)
        d.pop("output_tokens", None)
        return d
    finally:
        conn.close()


@router.get("/calendar")
def calendar(month: str | None = None, market: str | None = None):
    """返回当前月或上月的每日新闻数量。"""
    now = local_now()
    current_month = now.strftime("%Y-%m")
    previous_month = (now.date().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    month = month or current_month
    if month not in {current_month, previous_month}:
        raise HTTPException(400, "month is outside the two-month window")
    try:
        first, next_month = month_bounds(month)
        start, end = month_sql_bounds(month)
    except ValueError as exc:
        raise HTTPException(400, "month must be YYYY-MM") from exc
    conn = db.get_conn()
    try:
        where = [
            "datetime(COALESCE(n.published_at, n.collected_at)) >= datetime(?)",
            "datetime(COALESCE(n.published_at, n.collected_at)) < datetime(?)",
        ]
        params: list = [start, end]
        if market:
            where.append("n.market_tags LIKE ?")
            params.append(f'%"{market}"%')
        rows = conn.execute(
            f"""SELECT date(datetime(COALESCE(n.published_at, n.collected_at), '+8 hours')) AS day,
                       COUNT(*) AS count,
                       SUM(CASE WHEN n.analysis_status = 'analyzed' THEN 1 ELSE 0 END) AS analyzed
                FROM news_items n WHERE {' AND '.join(where)}
                GROUP BY day ORDER BY day""",
            params,
        ).fetchall()
        row_map = {r["day"]: {"count": r["count"], "analyzed": r["analyzed"] or 0} for r in rows}
        min_date = max(first, retention_start().date())
        max_date = min(next_month - dt.timedelta(days=1), now.date())
        days = []
        cursor = min_date
        while cursor <= max_date:
            key = cursor.isoformat()
            info = row_map.get(key, {"count": 0, "analyzed": 0})
            days.append({"date": key, **info})
            cursor += dt.timedelta(days=1)
        return {
            "month": month,
            "min_date": min_date.isoformat(),
            "max_date": max_date.isoformat(),
            "days": days,
        }
    finally:
        conn.close()


@router.get("/industries")
def industries(date: str | None = None, market: str | None = None):
    conn = db.get_conn()
    try:
        date = date or local_now().date().isoformat()
        try:
            date_start, date_end = date_sql_bounds(date)
        except ValueError as exc:
            raise HTTPException(400, "date must be YYYY-MM-DD") from exc
        date_where = [
            "datetime(COALESCE(n.published_at, n.collected_at)) >= datetime(?)",
            "datetime(COALESCE(n.published_at, n.collected_at)) < datetime(?)",
        ]
        date_params: list = [date_start, date_end]
        if market:
            date_where.append("n.market_tags LIKE ?")
            date_params.append(f'%"{market}"%')
        scope = " AND ".join(date_where)
        total = conn.execute(
            f"SELECT COUNT(DISTINCT n.id) AS n FROM news_items n WHERE {scope}", date_params
        ).fetchone()["n"]
        rows = conn.execute(
            f"""SELECT CASE WHEN n.analysis_status != 'analyzed' THEN '待分析'
                              ELSE COALESCE(ni.industry, a.industry, '其他') END AS industry,
                      COUNT(DISTINCT n.id) AS cnt
               FROM news_items n
               LEFT JOIN analyses a ON a.news_item_id = n.id
               LEFT JOIN news_industries ni ON ni.news_item_id = n.id
               WHERE {scope}
               GROUP BY CASE WHEN n.analysis_status != 'analyzed' THEN '待分析'
                             ELSE COALESCE(ni.industry, a.industry, '其他') END
               ORDER BY cnt DESC""",
            date_params,
        ).fetchall()
        return {
            "date": date,
            "items": [{"name": "全部", "count": total}]
            + [{"name": r["industry"], "count": r["cnt"]} for r in rows],
        }
    finally:
        conn.close()


@router.get("/companies")
def companies(q: str | None = None, limit: int = Query(20, ge=1, le=100)):
    conn = db.get_conn()
    try:
        where, params = "", []
        if q:
            where = "WHERE (c.name_zh LIKE ? OR c.name_en LIKE ?)"
            params = [f"%{q}%", f"%{q}%"]
        rows = conn.execute(
            f"""SELECT c.id, c.name_zh, c.name_en, c.primary_market, c.industry
                FROM companies c {where} ORDER BY c.id LIMIT ?""",
            (*params, limit),
        ).fetchall()
        out = []
        for c in rows:
            tks = conn.execute(
                "SELECT symbol, market, exchange FROM tickers WHERE company_id=? AND is_active=1",
                (c["id"],),
            ).fetchall()
            out.append(
                {
                    "id": c["id"],
                    "name_zh": c["name_zh"],
                    "name_en": c["name_en"],
                    "primary_market": c["primary_market"],
                    "industry": c["industry"],
                    "tickers": [dict(t) for t in tks],
                }
            )
        return {"items": out}
    finally:
        conn.close()


@router.get("/hot")
def hot(date: str | None = None, hours: int = Query(24, ge=1, le=168)):
    """热点时间线：按新闻发布时间聚合全部已抓取新闻。"""
    conn = db.get_conn()
    try:
        if date:
            try:
                date_start, date_end = date_sql_bounds(date)
            except ValueError as exc:
                raise HTTPException(400, "date must be YYYY-MM-DD") from exc
        else:
            end = local_now()
            date_start = utc_sql(end - dt.timedelta(hours=hours))
            date_end = utc_sql(end)
        rows = conn.execute(
            """SELECT n.id, COALESCE(n.published_at, n.collected_at) AS ts,
                      n.analysis_status, GROUP_CONCAT(DISTINCT ni.industry) AS industries,
                      a.impact
               FROM news_items n
               LEFT JOIN analyses a ON a.news_item_id = n.id
               LEFT JOIN news_industries ni ON ni.news_item_id = n.id
               WHERE datetime(COALESCE(n.published_at, n.collected_at)) >= datetime(?)
                 AND datetime(COALESCE(n.published_at, n.collected_at)) < datetime(?)
               GROUP BY n.id ORDER BY ts DESC""",
            (date_start, date_end),
        ).fetchall()
        buckets = defaultdict(int)
        bucket_status = defaultdict(lambda: {"pending": 0, "failed": 0, "analyzed": 0})
        for r in rows:
            ts = r["ts"] or ""
            try:
                parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                parsed = parsed.astimezone(ZoneInfo("Asia/Shanghai"))
                hour_bucket = parsed.strftime("%Y-%m-%d %H:00")
                label = parsed.strftime("%m-%d %H:00")
            except ValueError:
                hour_bucket, label = ts[:13], ts[:13]
            buckets[hour_bucket] += 1
            status = r["analysis_status"] if r["analysis_status"] in ("pending", "failed", "analyzed") else "pending"
            bucket_status[hour_bucket][status] += 1
        by_industry = defaultdict(int)
        for r in rows:
            raw_industries = r["industries"] if r["analysis_status"] == "analyzed" else "待分析"
            for industry in (raw_industries or "其他").split(","):
                by_industry[industry or "其他"] += 1
        timeline = []
        if date:
            local_day = dt.date.fromisoformat(date)
            for hour in range(24):
                start_local = dt.datetime.combine(local_day, dt.time(hour=hour), tzinfo=ZoneInfo("Asia/Shanghai"))
                bucket = start_local.strftime("%Y-%m-%d %H:00")
                end_local = start_local + dt.timedelta(hours=1)
                timeline.append({
                    "bucket": bucket,
                    "label": start_local.strftime("%H:00"),
                    "start": start_local.isoformat(),
                    "end": end_local.isoformat(),
                    "count": buckets.get(bucket, 0),
                    **bucket_status.get(bucket, {"pending": 0, "failed": 0, "analyzed": 0}),
                })
        else:
            timeline = [
                {"bucket": k, "label": k[5:], "start": k, "end": None, "count": v}
                for k, v in sorted(buckets.items())
            ]
        return {
            "date": date,
            "hours": hours,
            "timeline": timeline,
            "by_industry": [{"name": k, "count": v} for k, v in sorted(by_industry.items(), key=lambda x: -x[1])],
        }
    finally:
        conn.close()


@router.get("/summaries")
def summaries(kind: str | None = None, limit: int = Query(20, ge=1, le=50)):
    def display_time(value: str | None) -> str | None:
        if not value:
            return None
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return value

    conn = db.get_conn()
    try:
        where, params = "", []
        if kind:
            where = "WHERE kind = ?"
            params = [kind]
        rows = conn.execute(
            f"""SELECT id, kind, period_start, period_end, group_key, group_name, content, created_at
                FROM summaries {where} ORDER BY created_at DESC LIMIT ?""",
            (*params, limit),
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["period_start_local"] = display_time(item.get("period_start"))
            item["period_end_local"] = display_time(item.get("period_end"))
            item["created_at_local"] = display_time(item.get("created_at"))
            items.append(item)
        run_rows = conn.execute(
            """SELECT id, kind, period_start, period_end, group_name, status, error, updated_at
               FROM summary_runs WHERE (? IS NULL OR kind = ?)
               ORDER BY updated_at DESC LIMIT ?""",
            (kind, kind, limit),
        ).fetchall()
        runs = []
        for row in run_rows:
            item = dict(row)
            item["period_start_local"] = display_time(item.get("period_start"))
            item["period_end_local"] = display_time(item.get("period_end"))
            item["updated_at_local"] = display_time(item.get("updated_at"))
            runs.append(item)
        return {"items": items, "runs": runs}
    finally:
        conn.close()


def _summary_windows() -> dict[str, tuple[dt.datetime, dt.datetime, str]]:
    now = local_now()
    previous = (now.date() - dt.timedelta(days=1)).isoformat()
    prev_start, _ = day_bounds(previous)
    today_start, _ = day_bounds(now.date().isoformat())
    return {
        "daily": (prev_start, prev_start + dt.timedelta(days=1), "昨日财经总结"),
        "intraday": (today_start, today_start + dt.timedelta(hours=13), "今日午间总结"),
        "evening": (today_start + dt.timedelta(hours=13), today_start + dt.timedelta(days=1), "今日晚间总结"),
    }


@router.post("/summaries/generate")
async def generate_summaries(kind: Literal["daily", "intraday", "evening"] | None = None):
    from ..analyzer.summarizer import generate_daily_summary

    selected = [kind] if kind else ["daily", "intraday", "evening"]
    output = []
    for item_kind in selected:
        start, end, group_name = _summary_windows()[item_kind]
        start_sql, end_sql = utc_sql(start), utc_sql(end)
        conn = db.get_conn()
        try:
            conn.execute(
                """INSERT INTO summary_runs
                   (kind, period_start, period_end, group_name, status, error, updated_at)
                   VALUES (?, ?, ?, ?, 'generating', NULL, datetime('now'))
                   ON CONFLICT(kind, period_start, period_end) DO UPDATE SET
                     group_name=excluded.group_name, status='generating', error=NULL, updated_at=datetime('now')""",
                (item_kind, start_sql, end_sql, group_name),
            )
            conn.commit()
        finally:
            conn.close()
        result = None
        caught_error = None
        try:
            result = await generate_daily_summary(start, end, item_kind, group_name)
        except Exception as exc:
            logger.exception("简报生成失败: %s", group_name)
            caught_error = str(exc)[:500]
        conn = db.get_conn()
        try:
            persisted = conn.execute(
                """SELECT status, error, updated_at FROM summary_runs
                   WHERE kind=? AND period_start=? AND period_end=?""",
                (item_kind, start_sql, end_sql),
            ).fetchone()
            status = "success" if result else "failed"
            if status == "success":
                error = None
            else:
                error = caught_error or (persisted["error"] if persisted else None)
                error = error or "没有可用的已分析新闻或 AI 未返回内容"
            conn.execute(
                "UPDATE summary_runs SET status=?, error=?, updated_at=datetime('now') WHERE kind=? AND period_start=? AND period_end=?",
                (status, error, item_kind, start_sql, end_sql),
            )
            conn.commit()
            updated_at = conn.execute(
                "SELECT updated_at FROM summary_runs WHERE kind=? AND period_start=? AND period_end=?",
                (item_kind, start_sql, end_sql),
            ).fetchone()["updated_at"]
        finally:
            conn.close()
        output.append(
            {
                "kind": item_kind,
                "group_name": group_name,
                "status": status,
                "error": error,
                "period_start": start_sql,
                "period_end": end_sql,
                "period_start_local": start.isoformat(),
                "period_end_local": end.isoformat(),
                "updated_at": updated_at,
                "result": result if status == "success" else None,
            }
        )
    publish("summary", {"items": output})
    return {"items": output}


@router.get("/watchlist")
def watchlist():
    conn = db.get_conn()
    try:
        rows = conn.execute(
            """SELECT w.id, w.note, c.name_zh, c.name_en, t.symbol, t.market
               FROM watchlist w
               LEFT JOIN companies c ON c.id = w.company_id
               LEFT JOIN tickers t ON t.id = w.ticker_id
               ORDER BY w.created_at DESC"""
        ).fetchall()
        return {"items": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.post("/watchlist")
def add_watchlist(item: WatchlistItemIn):
    """按 symbol 加自选。如 '0700.HK'。"""
    conn = db.get_conn()
    try:
        tk = conn.execute(
            "SELECT id, company_id FROM tickers WHERE symbol = ? COLLATE NOCASE",
            (item.symbol,),
        ).fetchone()
        if not tk:
            raise HTTPException(404, f"ticker {item.symbol} 不在股票清单中")
        exists = conn.execute(
            "SELECT id FROM watchlist WHERE company_id = ?",
            (tk["company_id"],),
        ).fetchone()
        if exists:
            return {"status": "exists", "id": exists["id"]}
        cur = conn.execute(
            "INSERT INTO watchlist (company_id, ticker_id) VALUES (?, ?)",
            (tk["company_id"], tk["id"]),
        )
        conn.commit()
        return {"status": "added", "id": cur.lastrowid}
    finally:
        conn.close()


@router.delete("/watchlist/{item_id}")
def delete_watchlist(item_id: int):
    conn = db.get_conn()
    try:
        cur = conn.execute("DELETE FROM watchlist WHERE id = ?", (item_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "watchlist item not found")
        return {"status": "deleted"}
    finally:
        conn.close()


@router.get("/events")
async def events():
    """SSE 实时流：新新闻 / 新分析。"""
    queue: asyncio.Queue = asyncio.Queue()
    _subs.add(queue)

    async def gen():
        try:
            # 心跳防断连
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=25)
                    yield payload
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            _subs.discard(queue)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
