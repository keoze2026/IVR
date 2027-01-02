"""The support chat, and the messages sent by email and Telegram."""

import pytest
import requests
from rest_framework.test import APIClient

from apps.accounts.models import APIKey, Role, User
from apps.common import notify, tasks

pytestmark = pytest.mark.django_db


@pytest.fixture
def jane(organization):
    return User.objects.create_user("jane", "jane@example.com", "x",
                                    organization=organization)


@pytest.fixture
def channels(settings, monkeypatch, run_at_once):
    """Both channels configured; returns what was sent to Telegram."""
    settings.EMAIL_HOST = "smtp.example.com"
    settings.DEFAULT_FROM_EMAIL = "ivr@example.com"
    settings.SUPPORT_EMAIL = "help@example.com"
    settings.ALERT_TELEGRAM_BOT_TOKEN = "123:secret"  # noqa: S105
    settings.ALERT_TELEGRAM_CHAT_ID = "42"
    sent = []

    class Answer:
        ok = True

    monkeypatch.setattr(
        requests, "post", lambda url, json, timeout: sent.append(json["text"]) or Answer()
    )
    return sent


@pytest.fixture
def run_at_once(monkeypatch):
    """Run the message tasks in place instead of queueing them."""
    for task in (tasks.send_email, tasks.send_telegram, tasks.job_notice):
        monkeypatch.setattr(task, "delay", lambda *args, t=task: t.run(*args))


def as_user(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_a_conversation_both_ways(
    jane, channels, mailoutbox, django_capture_on_commit_callbacks
):
    admin = User.objects.create_superuser("root", "", "x")
    with django_capture_on_commit_callbacks(execute=True):
        asked = as_user(jane).post("/api/v1/support/messages/",
                                   {"body": "How do I top up?"}, format="json")
    assert asked.status_code == 201
    assert "How do I top up?" in channels[0]
    assert mailoutbox[0].to == ["help@example.com"]

    inbox = as_user(admin).get("/api/v1/platform/support/").json()["conversations"]
    assert [(c["username"], c["unread"]) for c in inbox] == [("jane", 1)]

    with django_capture_on_commit_callbacks(execute=True):
        as_user(admin).post(f"/api/v1/platform/support/{jane.pk}/",
                            {"body": "On the Wallets page."}, format="json")
    assert mailoutbox[1].to == ["jane@example.com"]
    messages = as_user(jane).get("/api/v1/support/messages/").json()["messages"]
    assert [(m["from_staff"], m["body"]) for m in messages] == [
        (False, "How do I top up?"), (True, "On the Wallets page."),
    ]


def test_conversations_are_private(jane, organization):
    as_user(jane).post("/api/v1/support/messages/", {"body": "private"}, format="json")
    colleague = User.objects.create_user("sam", password="x", organization=organization,
                                         role=Role.OWNER)
    client = as_user(colleague)
    assert client.get("/api/v1/support/messages/").json()["messages"] == []
    assert client.get("/api/v1/platform/support/").status_code == 403
    assert client.get(f"/api/v1/platform/support/{jane.pk}/").status_code == 403


def test_staff_cannot_be_impersonated_and_keys_cannot_chat(jane, organization):
    as_user(jane).post("/api/v1/support/messages/",
                       {"body": "hi", "from_staff": True}, format="json")
    assert not jane.support_messages.get().from_staff

    _key, raw = APIKey.generate(organization, "k")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert client.get("/api/v1/support/messages/").status_code == 403


def test_empty_and_endless_messages_are_refused(jane, monkeypatch):
    client = as_user(jane)
    url = "/api/v1/support/messages/"
    assert client.post(url, {"body": "  "}, format="json").status_code == 400
    assert client.post(url, {"body": "x" * 4001}, format="json").status_code == 400
    monkeypatch.setattr("apps.accounts.support.MAX_PER_HOUR", 1)
    assert client.post(url, {"body": "one"}, format="json").status_code == 201
    assert client.post(url, {"body": "two"}, format="json").status_code == 429


def test_contact_details_are_public(settings):
    settings.SUPPORT_EMAIL = "help@example.com"
    settings.SUPPORT_PHONE = settings.SUPPORT_HOURS = ""
    answer = APIClient().get("/api/v1/support/contact/")
    assert answer.json() == {"email": "help@example.com", "phone": "", "hours": ""}


def test_nothing_is_sent_until_configured(
    settings, jane, mailoutbox, django_capture_on_commit_callbacks
):
    settings.EMAIL_HOST = settings.ALERT_TELEGRAM_BOT_TOKEN = ""
    with django_capture_on_commit_callbacks(execute=True) as queued:
        notify.telegram("x")
        notify.email("a@example.com", "x", "x")
    assert not queued


def test_a_failed_send_does_not_reveal_the_bot_token(settings, monkeypatch):
    settings.ALERT_TELEGRAM_BOT_TOKEN = "123:secret"  # noqa: S105
    settings.ALERT_TELEGRAM_CHAT_ID = "42"

    def fail(url, **kwargs):
        raise requests.ConnectionError(f"cannot reach {url}")

    monkeypatch.setattr(requests, "post", fail)
    with pytest.raises(tasks.NotSent) as caught:
        tasks.send_telegram.run("x")
    assert "secret" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_a_broken_queue_does_not_break_the_caller(
    settings, monkeypatch, django_capture_on_commit_callbacks
):
    settings.ALERT_TELEGRAM_BOT_TOKEN = settings.ALERT_TELEGRAM_CHAT_ID = "x"

    def down(*args):
        raise ConnectionError

    monkeypatch.setattr(tasks.send_telegram, "delay", down)
    with django_capture_on_commit_callbacks(execute=True):
        notify.telegram("x")


def test_job_messages(
    organization, channels, redis_client, django_capture_on_commit_callbacks
):
    from apps.campaigns.models import CallerID, Campaign
    from apps.campaigns.services import pause, stop
    from apps.common.enums import CampaignStatus
    from apps.ivr.models import IVRFlow, IVRFlowVersion

    flow = IVRFlow.objects.create(organization=organization, name="f")
    version = IVRFlowVersion.objects.create(
        organization=organization, flow=flow, version=1, definition={})
    caller = CallerID.objects.create(organization=organization, phone_e164="+12125550100")
    campaign = Campaign.objects.create(
        organization=organization, name="January", caller_id=caller, flow_version=version,
        status=CampaignStatus.RUNNING)
    with django_capture_on_commit_callbacks(execute=True):
        pause(campaign, reason="lunch")
    with django_capture_on_commit_callbacks(execute=True):
        stop(campaign, reason="too many failures")
    texts = [t for t in channels if "January" in t]
    assert "Job paused: January" in texts[0]
    assert "lunch" in texts[0]
    assert "Job stopped" in texts[1]
    assert "Calls: 0" in texts[1]


def test_the_api_map_is_not_public():
    assert APIClient().get("/api/schema/").status_code in (401, 403)
