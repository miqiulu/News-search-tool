"""每日/盘中简报生成：把窗口内已分析新闻按行业、按公司分组，调用 ChatAnyWhere 生成 Markdown。

这是 Phase 2 的摘要增强：先实现按行业分组的日报骨架。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from .. import db
from ..config import secrets, settings
from ..date_utils import local_now, utc_sql
from .client import create_ai_client, create_fallback_client, format_provider_error

logger = logging.getLogger(__name__)

SUMMARIZER_PROMPT = """你是资深财经编辑，负责把一批已分类的财经新闻压缩成高信息密度的行业简报。

输入是按行业分组的新闻（每条含标题、影响级别、一句话AI摘要、公司）。
输出一份 Markdown 简报：
- 必须覆盖输入中出现的每个行业；每行业一段，用 "### 行业名" 开头
- 每个行业标题下写 2-4 个要点（- 开头），每个要点一句话，含关键公司名、市场影响和事实
- 开头第一行是 "## 今日财经速览"
- 结尾一段 "## 风险提示" 提醒最重要的利空
- 不要把多个行业合并成“其他”；没有新闻的行业不要编造内容
- 除标题、行业小节、要点和风险提示外，不输出前言、表格或 JSON

要求：客观、信息密集、不空谈。只输出 Markdown，不要多余解释。
"""


def _set_run(conn, kind: str, start: str, end: str, group_name: str, status: str, error: str | None = None) -> None:
    conn.execute(
        """INSERT INTO summary_runs
           (kind, period_start, period_end, group_name, status, error, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
           ON CONFLICT(kind, period_start, period_end) DO UPDATE SET
             group_name=excluded.group_name, status=excluded.status,
             error=excluded.error, updated_at=datetime('now')""",
        (kind, start, end, group_name, status, error),
    )
    conn.commit()


def _fetch_grouped(conn, start: str, end: str) -> dict[str, list[dict]]:
    """拉取窗口内已分析新闻，按行业分组。"""
    rows = conn.execute(
        """SELECT a.industry, n.title, a.impact, a.summary_zh, a.headline_impact,
                  (SELECT group_concat(c.name_zh, '、') FROM news_companies nc
                   JOIN companies c ON c.id = nc.company_id
                   WHERE nc.news_item_id = n.id) AS companies
           FROM news_items n
           JOIN analyses a ON a.news_item_id = n.id
           WHERE n.analysis_status = 'analyzed'
             AND datetime(COALESCE(n.published_at, n.collected_at)) >= datetime(?)
             AND datetime(COALESCE(n.published_at, n.collected_at)) < datetime(?)
             AND a.industry IS NOT NULL
           ORDER BY CASE a.impact WHEN 'high' THEN 3 WHEN 'medium' THEN 2
                                  WHEN 'low' THEN 1 ELSE 0 END DESC,
                    julianday(COALESCE(n.published_at, n.collected_at)) DESC
           LIMIT 300""",
        (start, end),
    ).fetchall()
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["industry"] or "其他", []).append(dict(r))
    return grouped


def _response_content(response) -> tuple[str, str | None]:
    """Return text and provider finish reason without assuming SDK details."""
    if not getattr(response, "choices", None):
        return "", None
    choice = response.choices[0]
    message = getattr(choice, "message", None)
    content = (getattr(message, "content", "") or "").strip()
    return content, getattr(choice, "finish_reason", None)


async def _complete_summary(client, model: str, messages: list[dict]) -> str:
    """Generate a brief and continue it when the model hits its output limit."""
    max_tokens = max(1000, int(settings.ai.summary_max_tokens))
    rounds = max(0, int(settings.ai.summary_continuation_rounds))
    response = await client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        messages=messages,
    )
    content, finish_reason = _response_content(response)
    if not content:
        return ""

    # Some providers omit finish_reason, so also use the required final section
    # as a conservative signal when a long response ends abruptly.
    for _ in range(rounds):
        if finish_reason != "length" and "## 风险提示" in content:
            break
        continuation_messages = [
            *messages,
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": (
                    "上一次输出在中途被截断。请只从截断处继续，不要重复已有内容；"
                    "继续完成所有遗漏的行业，并在最后补上完整的 ## 风险提示 小节。"
                ),
            },
        ]
        response = await client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=continuation_messages,
        )
        extra, finish_reason = _response_content(response)
        if not extra:
            break
        content = f"{content}\n\n{extra}"
    return content.strip()


async def generate_daily_summary(
    period_start: dt.datetime | None = None,
    period_end: dt.datetime | None = None,
    kind: str = "daily",
    group_name: str = "每日财经总结",
) -> dict | None:
    """按明确时间窗口生成简报；无窗口时兼容生成最近 24 小时简报。"""
    conn = db.get_conn()
    try:
        if period_start is None or period_end is None:
            period_end = local_now()
            period_start = period_end - dt.timedelta(hours=24)
        start = utc_sql(period_start)
        end = utc_sql(period_end)
        _set_run(conn, kind, start, end, group_name, "generating")
        if not settings.ai.enabled or not secrets.chatanywhere_api_key.strip():
            error = "AI 分析已关闭" if not settings.ai.enabled else "未配置 CHATANYWHERE_API_KEY"
            logger.warning("%s，跳过日报生成", error)
            _set_run(conn, kind, start, end, group_name, "failed", error)
            return None
        grouped = _fetch_grouped(conn, start, end)
        if not grouped:
            logger.info("无已分析新闻，跳过日报")
            _set_run(conn, kind, start, end, group_name, "failed", "没有可用的已分析新闻")
            return None

        # 组装给模型的输入
        sections = []
        for ind, items in sorted(grouped.items(), key=lambda kv: -len(kv[1])):
            lines = [f"### {ind}"]
            for it in items[:15]:
                imp = it["impact"] or ""
                lines.append(
                    f"- [{imp}] {it['title']} | {it['summary_zh'] or ''}"
                    f" | 公司: {it['companies'] or '—'}"
                )
            sections.append("\n".join(lines))
        user_content = (
            f"简报类型：{group_name}\n时间窗口（上海时间）：{period_start.isoformat()} ~ "
            f"{period_end.isoformat()}\n\n" + "\n\n".join(sections)
        )

        messages = [
            {"role": "system", "content": SUMMARIZER_PROMPT},
            {"role": "user", "content": user_content},
        ]
        client = create_ai_client()
        if client is None:
            _set_run(conn, kind, start, end, group_name, "failed", "未配置 CHATANYWHERE_API_KEY")
            return None
        active_model = settings.ai.model
        fallback_client = None
        try:
            content = await _complete_summary(client, active_model, messages)
            if not content:
                raise RuntimeError("ChatAnyWhere 返回内容为空")
        except Exception as exc:
            logger.warning("主 AI 日报请求失败: %s", exc)
            fallback_client = create_fallback_client()
            if fallback_client is None:
                _set_run(conn, kind, start, end, group_name, "failed", format_provider_error(exc))
                return None
            try:
                content = await _complete_summary(
                    fallback_client, settings.ai.fallback_model, messages
                )
                active_model = settings.ai.fallback_model
                if not content:
                    raise RuntimeError("OpenRouter 返回内容为空")
            except Exception as fallback_exc:
                logger.error("OpenRouter 日报调用失败: %s", fallback_exc)
                _set_run(conn, kind, start, end, group_name, "failed", format_provider_error(fallback_exc))
                return None
        finally:
            await client.close()
            if fallback_client is not None:
                await fallback_client.close()

        conn.execute(
            "DELETE FROM summaries WHERE kind = ? AND period_start = ? AND period_end = ?",
            (kind, start, end),
        )
        cur = conn.execute(
            """INSERT INTO summaries
               (kind, period_start, period_end, group_key, group_name, content, model)
               VALUES (?, ?, ?, 'all', ?, ?, ?)""",
            (kind, start, end, group_name, content, active_model),
        )
        conn.commit()
        _set_run(conn, kind, start, end, group_name, "success")
        logger.info("日报已生成，涉及 %d 个行业", len(grouped))
        return {"id": cur.lastrowid, "kind": kind, "period_start": start, "period_end": end}
    finally:
        conn.close()
