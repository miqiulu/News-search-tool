"""SMTP 邮件推送。"""
from __future__ import annotations

import smtplib
from email.mime.text import MIMEText

from ..config import secrets
from .base import BaseNotifier, register


@register
class EmailNotifier(BaseNotifier):
    name = "email"

    async def send(self, title: str, body: str) -> bool:
        if not (secrets.smtp_host and secrets.smtp_user and secrets.smtp_to):
            return False
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = title[:256]
        msg["From"] = secrets.smtp_user
        msg["To"] = secrets.smtp_to

        try:
            if secrets.smtp_port == 465:
                server = smtplib.SMTP_SSL(secrets.smtp_host, secrets.smtp_port, timeout=15)
            else:
                server = smtplib.SMTP(secrets.smtp_host, secrets.smtp_port, timeout=15)
                server.starttls()
            if secrets.smtp_user and secrets.smtp_password:
                server.login(secrets.smtp_user, secrets.smtp_password)
            server.sendmail(secrets.smtp_user, [secrets.smtp_to], msg.as_string())
            server.quit()
            return True
        except Exception:
            return False
