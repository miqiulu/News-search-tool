"""API 数据模型。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class NewsAnalysis(BaseModel):
    industry: str | None = None
    secondary_industries: list[str] = []
    sentiment: str | None = None
    sentiment_score: int | None = None
    impact: str | None = None
    summary_zh: str | None = None
    headline_impact: str | None = None
    market_tags: list[str] = []
    companies: list[dict[str, Any]] = []


class NewsItemOut(BaseModel):
    id: int
    source: str | None = None
    title: str
    summary: str | None = None
    url: str | None = None
    published_at: str | None = None
    market_tags: list[str] = []
    language: str | None = None
    source_count: int = 1
    analysis: NewsAnalysis | None = None


class CompanyOut(BaseModel):
    id: int
    name_zh: str | None = None
    name_en: str | None = None
    primary_market: str | None = None
    industry: str | None = None
    tickers: list[dict[str, Any]] = []


class WatchlistItemIn(BaseModel):
    symbol: str


class AdminLoginIn(BaseModel):
    password: str
