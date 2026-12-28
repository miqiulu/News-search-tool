"""推送通知抽象基类。"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class BaseNotifier(ABC):
    name: str = "base"

    @abstractmethod
    async def send(self, title: str, body: str) -> bool:
        """发送一条通知，成功返回 True。"""


NOTIFIERS: dict[str, type[BaseNotifier]] = {}


def register(cls: type[BaseNotifier]) -> type[BaseNotifier]:
    NOTIFIERS[cls.name] = cls
    return cls
