"""公司名 → 规范 ticker/company 匹配。

AI 返回的 companies 里的 ticker 只能来自清单（防幻觉），但公司名可能不在清单。
本模块把 AI 返回的公司名解析到 companies 表里的规范实体：
1. 若 AI 给了清单内 ticker → 直接解析。
2. 否则用 company_aliases 精确匹配名称。
3. 再用名称模糊匹配（相似度阈值），未匹配的记录日志待人工补别名。
"""
from __future__ import annotations

import json
import logging
import sqlite3

logger = logging.getLogger(__name__)


def resolve_ai_companies(conn: sqlite3.Connection, companies: list[dict]) -> list[dict]:
    """返回 [{company_id, ticker_id, symbol, name, relevance, is_primary}]。

    companies: AI 输出里的 companies 数组。
    """
    out: list[dict] = []
    primary_set = False
    for idx, c in enumerate(companies):
        name = (c.get("name") or "").strip()
        ticker = (c.get("ticker") or "").strip() or None
        market = (c.get("market") or "").strip() or None
        relevance = int(c.get("relevance") or 1)
        if relevance < 1:
            relevance = 1
        elif relevance > 5:
            relevance = 5

        company_id = None
        ticker_id = None
        symbol = None

        if ticker:
            row = conn.execute(
                "SELECT t.id AS ticker_id, t.company_id, t.symbol "
                "FROM tickers t WHERE t.symbol = ? COLLATE NOCASE",
                (ticker,),
            ).fetchone()
            if row:
                company_id = row["company_id"]
                ticker_id = row["ticker_id"]
                symbol = row["symbol"]

        if company_id is None and name:
            # 别名精确匹配
            row = conn.execute(
                "SELECT a.company_id, t.id AS ticker_id, t.symbol "
                "FROM company_aliases a "
                "LEFT JOIN tickers t ON t.company_id = a.company_id AND t.is_active=1 "
                "WHERE a.alias = ? COLLATE NOCASE LIMIT 1",
                (name,),
            ).fetchone()
            if row:
                company_id = row["company_id"]
                ticker_id = row["ticker_id"]
                symbol = row["symbol"]

        if company_id is None and name:
            # 名称模糊匹配（简单子串，避免引入重依赖）
            row = conn.execute(
                "SELECT id AS company_id FROM companies WHERE name_zh = ? COLLATE NOCASE "
                "UNION SELECT id AS company_id FROM companies WHERE name_en = ? COLLATE NOCASE LIMIT 1",
                (name, name),
            ).fetchone()
            if row:
                company_id = row["company_id"]
                tk = conn.execute(
                    "SELECT id, symbol FROM tickers WHERE company_id=? AND is_active=1 LIMIT 1",
                    (company_id,),
                ).fetchone()
                if tk:
                    ticker_id, symbol = tk["id"], tk["symbol"]

        if company_id is None:
            logger.info("[ticker_matcher] 未匹配公司名: %r (ticker=%r)", name, ticker)

        is_primary = (idx == 0) or (not primary_set and relevance >= 4)
        if is_primary:
            primary_set = True

        out.append(
            {
                "company_id": company_id,
                "ticker_id": ticker_id,
                "symbol": symbol,
                "name": name,
                "relevance": relevance,
                "is_primary": int(is_primary),
            }
        )
    return out


def load_prompt_ticker_list(conn: sqlite3.Connection, limit: int = 500) -> list[tuple[str, str, str]]:
    """给提示词用：精选股票清单 (symbol, market, name)。

    优先自选股 + 已有公司表里的公司。
    """
    rows = conn.execute(
        """SELECT t.symbol, t.market, COALESCE(t.name, c.name_zh, c.name_en) AS nm
           FROM tickers t JOIN companies c ON c.id = t.company_id
           WHERE t.is_active = 1
           ORDER BY t.id
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [(r["symbol"], r["market"], r["nm"] or "") for r in rows]


def save_company_matches(conn: sqlite3.Connection, news_item_id: int, matched: list[dict]) -> None:
    """把解析结果写入 news_companies 表。company_id 为 None 的跳过。"""
    for m in matched:
        if m["company_id"] is None:
            continue
        conn.execute(
            """INSERT OR REPLACE INTO news_companies
               (news_item_id, company_id, ticker_id, relevance, is_primary)
               VALUES (?,?,?,?,?)""",
            (news_item_id, m["company_id"], m["ticker_id"], m["relevance"], m["is_primary"]),
        )
