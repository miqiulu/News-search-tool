"""新闻标题和摘要的统一文本清洗。"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from ftfy import fix_text


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def clean_text(value: object | None) -> str | None:
    """Strip RSS markup, repair mojibake, and normalize whitespace."""
    if value is None:
        return None
    text = fix_text(str(value)).replace("\ufffd", "")
    parser = _TextExtractor()
    try:
        parser.feed(text)
        text = "".join(parser.parts) or text
    except Exception:
        pass
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def infer_market_tags(*values: object | None) -> list[str]:
    """Infer broad market tags from source text before AI analysis."""
    text = " ".join(str(v or "") for v in values).lower()
    rules = {
        "HK": ("港股", "香港", "恒生", "h股", ".hk", "hkex", "hong kong", "hang seng"),
        "CN": ("a股", "沪深", "上证", "深证", "创业板", "科创板", ".sh", ".sz", "人民币"),
        "US": ("美股", "美国股", "纳斯达克", "标普", "道琼斯", "s&p", "nasdaq", ".us", "us stock", "wall street"),
    }
    return [market for market, needles in rules.items() if any(n in text for n in needles)]
