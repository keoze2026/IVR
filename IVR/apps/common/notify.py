"""
Messages to people: email and Telegram.

Each channel does nothing until it is configured (`EMAIL_HOST`, or the Telegram
bot token and chat), so nothing here can stop the system working. Sending
happens in a background task, after the current database transaction commits.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction

logger = logging.getLogger("ivr.notify")


def email_ready() -> bool:
    return bool(settings.EMAIL_HOST)


def telegram_ready() -> bool:
    return bool(settings.ALERT_TELEGRAM_BOT_TOKEN and settings.ALERT_TELEGRAM_CHAT_ID)


def _later(task, *args) -> None:
    def enqueue():
        try:
            task.delay(*args)
        except Exception:
            # A message is never worth failing a call, a job or a payment for.
            logger.exception("could not queue a message")

    transaction.on_commit(enqueue)


def email(to: str, subject: str, body: str) -> None:
    from apps.common.tasks import send_email

    if to and email_ready():
        _later(send_email, to, subject, body)


def telegram(text: str) -> None:
    from apps.common.tasks import send_telegram

    if telegram_ready():
        _later(send_telegram, text)


def job(campaign_id, event: str, reason: str = "") -> None:
    """A job started, paused, stopped or finished."""
    from apps.common.tasks import job_notice

    if telegram_ready() or email_ready():
        _later(job_notice, str(campaign_id), event, reason)
