"""应用配置 — 读取 config.yaml + .env（密钥）。"""
from __future__ import annotations

from pathlib import Path
import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(
    __import__("os").environ.get("NEWS_TOOL_CONFIG", str(BASE_DIR / "config.yaml"))
)


# ---------- 非敏感配置（config.yaml） ----------

class EastmoneyConf(BaseModel):
    enabled: bool = True
    interval_seconds: int = 90
    page_size: int = 50


class SinaConf(BaseModel):
    enabled: bool = True
    interval_seconds: int = 180
    num: int = 50


class GoogleNewsConf(BaseModel):
    enabled: bool = True
    interval_seconds: int = 300
    queries: list[str] = Field(default_factory=lambda: ["财经", "港股 上市公司", "美股", "hong kong stock"])
    per_stock_queries: bool = False
    max_queries_per_run: int = 20
    request_gap_seconds: float = 2.0
    query_concurrency: int = 4


class CollectorsConf(BaseModel):
    max_concurrency: int = 3
    eastmoney: EastmoneyConf = Field(default_factory=EastmoneyConf)
    sina: SinaConf = Field(default_factory=SinaConf)
    google_news: GoogleNewsConf = Field(default_factory=GoogleNewsConf)


class AIConf(BaseModel):
    enabled: bool = True
    background_analysis: bool = True
    provider: str = "chatanywhere"
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.chatanywhere.tech/v1"
    batch_max_items: int = 20
    request_concurrency: int = 2
    request_retries: int = 2
    # Summary output can include many industry sections. A larger budget plus
    # continuation requests prevents a valid brief from ending mid-sentence.
    summary_max_tokens: int = 8000
    summary_continuation_rounds: int = 2
    prompt_version: str = "v1"
    morning_summary_time: str = "09:00"
    midday_summary_time: str = "13:00"
    evening_summary_time: str = "23:59"
    timezone: str = "Asia/Shanghai"
    fallback_enabled: bool = True
    fallback_model: str = "nvidia/nemotron-3-super-120b-a12b:free"
    fallback_base_url: str = "https://openrouter.ai/api/v1"


class NotifierConf(BaseModel):
    enabled: bool = False


class NotifiersConf(BaseModel):
    serverchan: NotifierConf = Field(default_factory=NotifierConf)
    telegram: NotifierConf = Field(default_factory=NotifierConf)
    email: NotifierConf = Field(default_factory=NotifierConf)


class WatchlistItem(BaseModel):
    symbol: str


class SchedulerConf(BaseModel):
    enabled: bool = True


class DatabaseConf(BaseModel):
    path: str = "./data/news.db"


class Settings(BaseModel):
    database: DatabaseConf = Field(default_factory=DatabaseConf)
    collectors: CollectorsConf = Field(default_factory=CollectorsConf)
    ai: AIConf = Field(default_factory=AIConf)
    scheduler: SchedulerConf = Field(default_factory=SchedulerConf)
    notifiers: NotifiersConf = Field(default_factory=NotifiersConf)
    watchlist: list[WatchlistItem] = Field(default_factory=list)


def load_settings() -> Settings:
    if CONFIG_PATH.exists():
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    else:
        raw = {}
    return Settings(**raw)


settings = load_settings()


# ---------- 密钥（.env / 环境变量） ----------

class Secrets(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    chatanywhere_api_key: str = ""
    openrouter_api_key: str = ""
    admin_password: str = ""
    access_token: str = ""
    access_token: str = ""
    serverchan_key: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_to: str = ""


secrets = Secrets()


def db_path() -> Path:
    p = Path(settings.database.path)
    if not p.is_absolute():
        p = BASE_DIR / p
    return p
