"""AI 分析流水线：pending 新闻 → 批量调 ChatAnyWhere → 结构化结果入库。

成本控制：系统提示词（含精选股票清单）用 prompt caching，新闻列表放 user 消息。
"""
from __future__ import annotations

import json
import logging
import asyncio
import time
from typing import Any

import openai

from .. import db
from ..config import secrets, settings
from .client import create_ai_client, create_fallback_client, format_provider_error
from .prompt import ANALYSIS_SCHEMA, build_system_prompt
from .ticker_matcher import load_prompt_ticker_list, resolve_ai_companies, save_company_matches

logger = logging.getLogger(__name__)

SYSTEM_PROMPT: str | None = None  # 缓存构建结果
SYSTEM_TICKER_FP: str | None = None


def _system_prompt(conn) -> str:
    global SYSTEM_PROMPT, SYSTEM_TICKER_FP
    ticker_list = load_prompt_ticker_list(conn)
    fp = json.dumps(ticker_list, ensure_ascii=False)
    if SYSTEM_PROMPT is None or fp != SYSTEM_TICKER_FP:
        SYSTEM_PROMPT = build_system_prompt(ticker_list)
        SYSTEM_TICKER_FP = fp
    return SYSTEM_PROMPT


def _fetch_pending(conn, limit: int, today_first: bool = False) -> list[dict]:
    order = "collected_at DESC"
    params: tuple = (limit,)
    if today_first:
        from ..date_utils import date_sql_bounds, local_now

        today_start, today_end = date_sql_bounds(local_now().date().isoformat())
        order = "CASE WHEN datetime(COALESCE(published_at, collected_at)) >= datetime(?) AND datetime(COALESCE(published_at, collected_at)) < datetime(?) THEN 0 ELSE 1 END, collected_at DESC"
        params = (today_start, today_end, limit)
    rows = conn.execute(
        f"""SELECT id, title, summary, published_at, language
           FROM news_items
           WHERE analysis_status IN ('pending', 'failed')
           ORDER BY {order}
           LIMIT ?""",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_pending_pending_only(conn, limit: int, today_first: bool = False) -> list[dict]:
    """Fetch only never-attempted items after the worker's one-time failed retry pass."""
    order = "collected_at DESC"
    params: tuple = (limit,)
    if today_first:
        from ..date_utils import date_sql_bounds, local_now
        today_start, today_end = date_sql_bounds(local_now().date().isoformat())
        order = "CASE WHEN datetime(COALESCE(published_at, collected_at)) >= datetime(?) AND datetime(COALESCE(published_at, collected_at)) < datetime(?) THEN 0 ELSE 1 END, collected_at DESC"
        params = (today_start, today_end, limit)
    rows = conn.execute(
        f"""SELECT id, title, summary, published_at, language
           FROM news_items WHERE analysis_status = 'pending'
           ORDER BY {order} LIMIT ?""", params
    ).fetchall()
    return [dict(r) for r in rows]


def _mark(conn, news_id: int, status: str) -> None:
    conn.execute(
        "UPDATE news_items SET analysis_status = ? WHERE id = ?", (status, news_id)
    )


def _mark_error(conn, news_id: int, error: str | None) -> None:
    conn.execute("UPDATE news_items SET analysis_error = ? WHERE id = ?", (error, news_id))


def _user_payload(items: list[dict]) -> str:
    """构造 user 消息：编号列表给模型，条目以 id 为锚。"""
    lines = []
    for it in items:
        pub = it.get("published_at") or ""
        title = it.get("title") or ""
        summary = (it.get("summary") or "")[:400]
        lang = it.get("language") or "zh"
        lines.append(f"### [{it['id']}]  ({lang}) {pub}\n标题: {title}\n摘要: {summary}")
    return "\n\n".join(lines)


def _clamp_score(score: Any) -> int:
    try:
        s = int(score)
    except (TypeError, ValueError):
        return 0
    return max(-5, min(5, s))


def _persist_analysis(conn, item_id: int, model: str, result: dict, usage) -> None:
    companies_raw = result.get("companies") or []
    matched = resolve_ai_companies(conn, companies_raw)

    row = conn.execute("SELECT market_tags FROM news_items WHERE id = ?", (item_id,)).fetchone()
    try:
        existing_tags = json.loads(row["market_tags"] or "[]") if row else []
    except (TypeError, json.JSONDecodeError):
        existing_tags = []
    ai_tags = result.get("market_tags") or []
    market_tags = []
    for tag in [*existing_tags, *ai_tags]:
        if tag in ("HK", "CN", "US") and tag not in market_tags:
            market_tags.append(tag)
    conn.execute(
        "UPDATE news_items SET market_tags = ? WHERE id = ?",
        (json.dumps(market_tags, ensure_ascii=False), item_id),
    )

    conn.execute(
        """INSERT OR REPLACE INTO analyses
           (news_item_id, model, prompt_version, industry, secondary_industries,
            sentiment, sentiment_score, impact, summary_zh, headline_impact,
            companies, raw_json, input_tokens, output_tokens)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            item_id,
            model,
            settings.ai.prompt_version,
            result.get("industry"),
            json.dumps(result.get("secondary_industries") or [], ensure_ascii=False),
            result.get("sentiment"),
            _clamp_score(result.get("sentiment_score")),
            result.get("impact"),
            result.get("summary_zh"),
            result.get("headline_impact"),
            json.dumps(matched, ensure_ascii=False),
            json.dumps(result, ensure_ascii=False),
            getattr(usage, "prompt_tokens", getattr(usage, "input_tokens", None)),
            getattr(usage, "completion_tokens", getattr(usage, "output_tokens", None)),
        ),
    )
    save_company_matches(conn, item_id, matched)

    # 行业标签
    industries = [result.get("industry")] if result.get("industry") else []
    industries += result.get("secondary_industries") or []
    for ind in industries:
        if ind:
            conn.execute(
                "INSERT OR IGNORE INTO news_industries (news_item_id, industry) VALUES (?,?)",
                (item_id, ind),
            )
    _mark(conn, item_id, "analyzed")
    _mark_error(conn, item_id, None)


async def _process_analysis_batch(batch, system, primary_client, fallback_client, today_first):
    """Request and persist one batch; independent batches may run concurrently."""
    started_at = time.perf_counter()
    client = primary_client or fallback_client
    model = settings.ai.model if primary_client is not None else settings.ai.fallback_model
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": _user_payload(batch)},
    ]
    try:
        try:
            resp = await _request_completion(client, messages, model)
        except Exception:
            if client is not fallback_client and fallback_client is not None:
                logger.warning("主 AI 请求失败，切换 OpenRouter fallback: %s", model)
                model = settings.ai.fallback_model
                resp = await _request_completion(fallback_client, messages, model)
            else:
                raise

        remaining_ids = {item["id"] for item in batch}
        conn = db.get_conn()
        processed = 0
        processed_ids: list[int] = []
        try:
            for item_result in (_extract_result(resp).get("items") or []):
                item_id = item_result.get("id")
                if item_id is None or item_id not in remaining_ids:
                    continue
                _persist_analysis(conn, item_id, model, item_result, resp.usage)
                remaining_ids.discard(item_id)
                processed_ids.append(item_id)
                processed += 1
            for item_id in remaining_ids:
                _mark(conn, item_id, "failed")
                _mark_error(conn, item_id, "AI 未返回该新闻的有效分析")
            conn.commit()
        finally:
            conn.close()
        failed = len(remaining_ids)
        error = None
    except Exception as exc:
        error = format_provider_error(exc)
        logger.error("AI 分析批次失败: %s", error)
        conn = db.get_conn()
        try:
            for item in batch:
                _mark(conn, item["id"], "failed")
                _mark_error(conn, item["id"], error)
            conn.commit()
        finally:
            conn.close()
        processed, failed = 0, len(batch)
        processed_ids = []
        remaining_ids = {item["id"] for item in batch}

    progress_conn = db.get_conn()
    try:
        pending_total = progress_conn.execute(
            "SELECT COUNT(*) AS n FROM news_items WHERE analysis_status='pending'"
        ).fetchone()["n"]
        from ..date_utils import date_sql_bounds, local_now
        today_start, today_end = date_sql_bounds(local_now().date().isoformat())
        pending_today = progress_conn.execute(
            """SELECT COUNT(*) AS n FROM news_items
               WHERE analysis_status='pending'
                 AND datetime(COALESCE(published_at, collected_at)) >= datetime(?)
                 AND datetime(COALESCE(published_at, collected_at)) < datetime(?)""",
            (today_start, today_end),
        ).fetchone()["n"]
    finally:
        progress_conn.close()
    from ..api import publish
    publish("analysis", {
        "count": processed,
        "failed": failed,
        "news_ids": sorted({*processed_ids, *remaining_ids}),
        "pending": pending_total,
        "pending_today": pending_today,
        "analysis_scope": "today-first" if today_first else "default",
        "model": model,
        "error": error,
    })
    logger.info(
        "AI 分析批次完成 %.2fs model=%s processed=%s failed=%s",
        time.perf_counter() - started_at, model, processed, failed,
    )
    return processed


async def run_analysis_batch(max_items: int | None = None, today_first: bool = False, include_failed: bool = True) -> int:
    """Run bounded concurrent AI batches and return the number of successes."""
    primary_client = create_ai_client()
    fallback_client = create_fallback_client()
    if primary_client is None and fallback_client is None:
        logger.warning("未配置可用 AI API key，跳过 AI 分析")
        return 0

    limit = max_items or settings.ai.batch_max_items
    started_at = time.perf_counter()
    conn = db.get_conn()
    try:
        pending = (_fetch_pending(conn, limit, today_first=today_first)
                   if include_failed else _fetch_pending_pending_only(conn, limit, today_first=today_first))
        if not pending:
            return 0
        for item in pending:
            _mark(conn, item["id"], "queued")
        conn.commit()
        system = _system_prompt(conn)

        concurrency = max(1, settings.ai.request_concurrency)
        batch_size = max(1, (len(pending) + concurrency - 1) // concurrency)
        batches = [pending[i:i + batch_size] for i in range(0, len(pending), batch_size)]
        semaphore = asyncio.Semaphore(concurrency)

        async def run_one(batch):
            async with semaphore:
                return await _process_analysis_batch(
                    batch, system, primary_client, fallback_client, today_first
                )

        results = await asyncio.gather(*(run_one(batch) for batch in batches))
        processed = sum(results)
        logger.info(
            "AI 分析循环结束 %.2fs processed=%s batches=%s concurrency=%s today_first=%s",
            time.perf_counter() - started_at, processed, len(batches), concurrency, today_first,
        )
        return processed
    finally:
        conn.close()
        if primary_client is not None:
            await primary_client.close()
        if fallback_client is not None and fallback_client is not primary_client:
            await fallback_client.close()


async def _request_completion(client, messages, model: str):
    """Retry transient provider failures while supporting endpoints without response_format."""
    attempts = max(1, settings.ai.request_retries + 1)
    for attempt in range(attempts):
        try:
            try:
                return await client.chat.completions.create(
                    model=model,
                    max_tokens=16000,
                    response_format={"type": "json_object"},
                    messages=messages,
                )
            except openai.BadRequestError:
                return await client.chat.completions.create(
                    model=model,
                    max_tokens=16000,
                    messages=messages,
                )
        except Exception:
            if attempt >= attempts - 1:
                raise
            await asyncio.sleep(min(2.0, 0.35 * (2 ** attempt)))


def _extract_result(resp) -> dict[str, Any]:
    """从 OpenAI-compatible response 中提取结构化 JSON。"""
    content = getattr(resp.choices[0].message, "content", "") if resp.choices else ""
    return _extract_json_object(content or "")


def _extract_json_object(text: str) -> dict[str, Any]:
    """从可能含前后缀文字的文本里提取第一个顶层 JSON 对象。"""
    if not text.strip():
        return {"items": []}
    # 逐字符扫描，找到第一个 '{' 后尝试平衡解析
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    try:
                        obj = json.loads(candidate)
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)
    logger.warning("无法从 AI 输出中解析 JSON 对象")
    return {"items": []}
