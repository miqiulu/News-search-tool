"""导入精选股票清单 seed.csv 到 companies / tickers / company_aliases。

csv 列（8 列核心 + 若干别名列）：
name_zh, name_en, primary_market, industry, symbol, market, exchange, alias1, alias2, ...
"""
from __future__ import annotations

import csv
import logging
from pathlib import Path

from .. import db

logger = logging.getLogger(__name__)

SEED_PATH = Path(__file__).resolve().parent / "seed.csv"


def import_seed(path: Path | None = None) -> int:
    """导入 seed，返回新增公司数。幂等：已存在则跳过。"""
    p = path or SEED_PATH
    if not p.exists():
        logger.warning("seed.csv 不存在: %s", p)
        return 0

    conn = db.get_conn()
    created = 0
    try:
        with p.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                row = {k.strip(): (v or "").strip() for k, v in row.items()}
                name_zh = row.get("name_zh") or ""
                name_en = row.get("name_en") or ""
                if not (name_zh or name_en):
                    continue
                symbol = row.get("ticker_symbol") or ""
                market = row.get("ticker_market") or row.get("primary_market") or ""
                exchange = row.get("ticker_exchange") or ""

                # 已存在公司？优先按 ticker 归并（同 symbol 复用公司）
                existing = None
                if symbol:
                    existing = conn.execute(
                        "SELECT c.id FROM tickers t JOIN companies c ON c.id = t.company_id "
                        "WHERE t.symbol = ? COLLATE NOCASE",
                        (symbol,),
                    ).fetchone()
                if existing:
                    company_id = existing["id"]
                else:
                    existing = conn.execute(
                        "SELECT id FROM companies WHERE name_zh=? AND name_en=?",
                        (name_zh or None, name_en or None),
                    ).fetchone()
                    if existing:
                        company_id = existing["id"]
                    else:
                        cur = conn.execute(
                            """INSERT INTO companies (name_zh, name_en, primary_market, industry)
                               VALUES (?,?,?,?)""",
                            (name_zh or None, name_en or None, row.get("primary_market") or None, row.get("industry") or None),
                        )
                        company_id = cur.lastrowid
                        created += 1

                # ticker
                if symbol and market:
                    conn.execute(
                        """INSERT OR IGNORE INTO tickers
                           (company_id, market, symbol, exchange, name)
                           VALUES (?,?,?,?,?)""",
                        (company_id, market, symbol, exchange, name_zh or name_en),
                    )

                # 别名（含 ticker 本体和公司名）
                aliases = [name_zh, name_en]
                for k in ("alias1", "alias2", "alias3", "alias4"):
                    if row.get(k):
                        aliases.append(row[k])
                if symbol:
                    aliases.append(symbol)
                for alias in aliases:
                    if not alias:
                        continue
                    conn.execute(
                        """INSERT OR IGNORE INTO company_aliases (company_id, alias, alias_type, lang)
                           VALUES (?,?,'name','zh')""",
                        (company_id, alias),
                    )
            conn.commit()
        logger.info("seed 导入完成，新增公司 %d 家", created)
        return created
    finally:
        conn.close()
