"""采集器包：导入即注册所有采集器。"""
from . import eastmoney, google_news, sina  # noqa: F401
from .base import BaseCollector, COLLECTORS, CollectResult, register  # noqa: F401

__all__ = ["BaseCollector", "COLLECTORS", "CollectResult", "register"]
