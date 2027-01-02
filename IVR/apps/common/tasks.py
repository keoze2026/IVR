"""Background sending of email and Telegram messages. See notify.py."""

from __future__ import annotations

import requests
from celery import shared_task
from django.conf import settings


class NotSent(Exception):
    """A message was not accepted. Never carries the address or the bot token."""


_RETRY = {
    "autoretry_for": (NotSent,), "max_retries": 5,
    "retry_backoff": 10, "retry_backoff_max": 600,
}


@shared_task(name="notify.send_email", **_RETRY)
def send_email(to: str, subject: str, body: str) -> None:
    from django.core.mail import send_mail

    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [to])
    except OSError as exc:  # smtplib's errors are all OSErrors
        raise NotSent(f"email: {exc.__class__.__name__}") from None


@shared_task(name="notify.send_telegram", **_RETRY)
def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{settings.ALERT_TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        answer = requests.post(
            url, json={"chat_id": settings.ALERT_TELEGRAM_CHAT_ID, "text": text[:4000]},
            timeout=10,
        )
    except requests.RequestException as exc:
        # The address holds the bot token, so the original error is not logged.
        raise NotSent(f"telegram: {exc.__class__.__name__}") from None
    if not answer.ok:
        raise NotSent(f"telegram answered {answer.status_code}")


_EVENTS = {
    "started": "▶️ Job started",
    "resumed": "▶️ Job resumed",
    "paused": "⏸ Job paused",
    "stopped": "⏹ Job stopped",
    "completed": "✅ Job finished",
    "blocked": "⚠️ Scheduled job could not start",
}


@shared_task(name="notify.job")
def job_notice(campaign_id: str, event: str, reason: str = "") -> None:
    from django.db.models import Count, Q

    from apps.campaigns.models import Campaign
    from apps.common import notify
    from apps.common.enums import CallStatus
    from apps.telephony.models import CallLog

    campaign = (
        Campaign.objects.unscoped().select_related("organization", "created_by")
        .filter(pk=campaign_id).first()
    )
    if campaign is None:
        return
    lines = [f"{_EVENTS[event]}: {campaign.name}",
             f"Organisation: {campaign.organization.name}"]
    if reason:
        lines.append(f"Reason: {reason}")
    if event in {"stopped", "completed"}:
        calls = CallLog.objects.unscoped().filter(campaign=campaign).aggregate(
            total=Count("pk"), answered=Count("pk", filter=Q(status=CallStatus.COMPLETED))
        )
        lines.append(f"Calls: {calls['total']}, answered: {calls['answered']}")
    text = "\n".join(lines)
    notify.telegram(text)
    if event in {"stopped", "completed", "blocked"} and campaign.created_by:
        notify.email(campaign.created_by.email, lines[0], text)
