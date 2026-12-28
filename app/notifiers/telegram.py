"""Telegram Bot 推送。"""
from __future__ import annotations

import httpx

from ..config import secrets
from .base import BaseNotifier, register

URL = "https://api.telegram.org/bot{token}/sendMessage"


@register
class TelegramNotifier(BaseNotifier):
    name = "telegram"

    async def send(self, title: str, body: str) -> bool:
        if not (secrets.telegram_bot_token and secrets.telegram_chat_id):
            return False
        async with httpx.AsyncClient(timeout=10) as session:
            resp = await session.post(
                URL.format(token=secrets.telegram_bot_token),
                json={
                    "chat_id": secrets.telegram_chat_id,
                    "text": f"**{title}**\n\n{body}",
                    "parse_mode": "Markdown",
                },
            )
            resp.raise_for_status()
            return resp.json().get("ok") is True
