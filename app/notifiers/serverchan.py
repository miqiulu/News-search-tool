"""Server酱 → 微信推送。"""
from __future__ import annotations

import httpx

from ..config import secrets
from .base import BaseNotifier, register

URL = "https://sctapi.ftqq.com/{key}.send"


@register
class ServerChanNotifier(BaseNotifier):
    name = "serverchan"

    async def send(self, title: str, body: str) -> bool:
        if not secrets.serverchan_key:
            return False
        async with httpx.AsyncClient(timeout=10) as session:
            resp = await session.post(
                URL.format(key=secrets.serverchan_key),
                data={"title": title[:256], "desp": body},
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("code") == 0
