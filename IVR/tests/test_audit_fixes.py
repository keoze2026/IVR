"""Faults found in the December 2026 code audit. Each test pins the right behaviour."""

import datetime as dt

import pytest
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIRequestFactory, force_authenticate

from tests.test_dial_path import (  # noqa
    FakeProvider,
    dial,
    install_provider,
    provider,
    run_dispatch,
)
from tests.test_job_options import create

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def noon():
    with freeze_time("2026-08-12 15:00:00"):
        yield


@pytest.fixture(autouse=True)
def quiet_tasks(monkeypatch):
    from celery.app.task import Task

    sent = []
    monkeypatch.setattr(
        Task,
        "apply_async",
        lambda self, args=None, kwargs=None, **o: sent.append((self.name, args, kwargs)),
    )
    return sent


def calls(d, **kw):
    from apps.telephony.models import CallLog

    base = {
        "organization": d["org"],
        "campaign": d["campaign"],
        "contact": d["contact"],
        "flow_version_id": d["campaign"].flow_version_id,
        "provider": "twilio",
        "provider_call_sid": "CA1",
        "from_number": "+15005550006",
        "to_number": d["number"],
        "attempt_number": 1,
    }
    base.update(kw)
    return CallLog.objects.create(**base)


def test_prerendered_tts_url_is_in_play_body(monkeypatch):
    from apps.common import storage
    from apps.ivr import renderers, runtime

    monkeypatch.setattr(storage, "signed_url", lambda *a, **k: "https://x/a.mp3")
    flow = {
        "definition": {"default_locale": "en"},
        "rendered_prompts": {"n:prompt": {"en": "k"}},
    }
    v = runtime.prompt_verbs({"kind": "tts", "text": "hi"}, flow, "n", {}, "en")
    assert "<Play>https://x/a.mp3</Play>" in renderers.render(runtime.Plan(verbs=v))


def test_whisper_url_reaches_whisper_view(dial):
    from apps.ivr import runtime
    from apps.ivr.models import TransferEndpoint
    from apps.ivr.state import CallState
    from apps.telephony.webhooks import BaseWebhookView

    ep = TransferEndpoint.objects.create(
        organization=dial["org"], name="a", destination="+12125550199"
    )
    flow = {
        "definition": {
            "nodes": {
                "t": {
                    "type": "transfer",
                    "endpoint": str(ep.pk),
                    "whisper": {"kind": "say", "text": "x"},
                }
            }
        }
    }
    view = BaseWebhookView()
    view.provider_name = "telnyx"
    p = runtime.plan_node(
        flow, "t", CallState("s"), {}, action_url_for=view.action_url_factory("s")
    )
    assert "/ivr/whisper/" in p.verbs[0].children[0].attrs["url"]


def test_failed_transfer_not_reported_transferred(dial):
    from apps.ivr import runtime
    from apps.ivr.models import TransferEndpoint
    from apps.ivr.state import CallState

    ep = TransferEndpoint.objects.create(
        organization=dial["org"], name="a", destination="+12125550199"
    )
    st = CallState("s")
    flow = {"definition": {"nodes": {"t": {"type": "transfer", "endpoint": str(ep.pk)}}}}
    runtime.plan_node(flow, "t", st, {}, action_url_for=lambda n: "u")
    st.set_disposition("abandoned")
    assert st.disposition != "transferred"


def test_org_rate_limit_shared_by_campaigns(dial):
    from apps.campaigns.models import Campaign, CampaignContact
    from apps.campaigns.pacer import pace
    from apps.common.utils import phone_hash
    from apps.contacts.models import Contact

    org = dial["org"]
    org.max_cps = 2
    org.max_concurrent_channels = 2
    org.save()
    a = dial["campaign"]
    total = 0
    dial["semaphore"].clear()
    b = Campaign.unfiltered.get(pk=a.pk)
    b.pk = None
    b.id = None
    b._state.adding = True
    import uuid

    b.id = uuid.uuid4()
    b.save()
    for k, c in enumerate([a, b]):
        Campaign.unfiltered.filter(pk=c.pk).update(cps_limit=2, max_concurrent_channels=2)
        for i in range(5):
            n = f"+1212555{k}{i:03d}"
            ct = Contact.objects.create(
                organization=org,
                contact_list=dial["contact"].contact_list,
                phone_e164=n,
                phone_hash=phone_hash(n),
            )
            CampaignContact.objects.create(organization=org, campaign=c, contact=ct)
        total += pace(Campaign.unfiltered.select_related("organization").get(pk=c.pk))[
            "dispatched"
        ]
    assert total <= 2, f"org limit 2, dispatched {total}"


def test_live_long_call_not_finalised_by_sweep(dial, monkeypatch, quiet_tasks):
    import apps.dialer.providers as providers_pkg
    from apps.telephony import tasks
    from apps.telephony.models import CallLog

    c = calls(dial, status="in_progress")
    CallLog.unfiltered.filter(pk=c.pk).update(
        created_at=timezone.now() - dt.timedelta(minutes=20)
    )

    class Live(FakeProvider):
        def fetch_call(self, sid):
            return {"status": "in-progress"}

        def normalise_status(self, s):
            return "in_progress"

    monkeypatch.setattr(providers_pkg, "get_provider", lambda *_: Live())
    tasks.sweep_stuck_calls.run()
    assert "telephony.finalise_call" not in [t[0] for t in quiet_tasks]


def test_number_on_a_long_call_not_requeued(dial, monkeypatch):
    from apps.campaigns.models import CampaignContact
    from apps.telephony import tasks

    calls(dial, status="in_progress")
    CampaignContact.unfiltered.filter(pk=dial["row"].pk).update(
        claimed_at=timezone.now() - dt.timedelta(minutes=16)
    )
    tasks.sweep_stuck_calls.run()
    dial["row"].refresh_from_db()
    assert dial["row"].state != "pending"


def test_redelivered_task_does_not_dial_twice(dial, provider):
    run_dispatch(dial)
    provider.sid = "CA-second"
    run_dispatch(dial)
    assert len(provider.requests) == 1


def test_rejected_calls_count_to_autostop(dial, monkeypatch):
    from apps.campaigns.models import Campaign
    from apps.dialer.providers.base import ProviderCallError

    install_provider(
        monkeypatch,
        FakeProvider(raises=ProviderCallError("bad caller id", code="21210", status=400)),
    )
    Campaign.unfiltered.filter(pk=dial["campaign"].pk).update(autostop_after_failures=1)
    run_dispatch(dial)
    dial["campaign"].refresh_from_db()
    assert dial["campaign"].status == "stopped"


def test_answering_machine_is_not_autostop_failure(dial):
    from unittest import mock

    import apps.dialer.providers as providers_pkg
    from apps.campaigns.models import Campaign
    from apps.ivr import state
    from apps.telephony.amd import handle_amd_result
    from apps.telephony.tasks import finalise_call

    Campaign.unfiltered.filter(pk=dial["campaign"].pk).update(
        autostop_after_failures=1, hangup_on_machine=True
    )
    c = calls(dial, status="completed", answered_at=timezone.now())
    state.create(
        "CA1",
        campaign_id=str(dial["campaign"].pk),
        organization_id=str(dial["org"].pk),
        queue_row_id=str(dial["row"].pk),
    )
    fake = mock.Mock()
    fake.normalise_answered_by.return_value = "machine_start"
    with mock.patch.object(providers_pkg, "get_provider", lambda *_: fake):
        handle_amd_result("twilio", "CA1", {"AnsweredBy": "machine_start"})
    finalise_call.run(str(c.pk), "completed")
    dial["campaign"].refresh_from_db()
    assert dial["campaign"].status != "stopped"


def test_emergency_hangup_uses_calls_own_carrier(dial, quiet_tasks):
    from apps.campaigns.services import stop

    calls(dial, status="in_progress", provider="telnyx")
    stop(dial["campaign"], hangup_live=True)
    h = [a for n, a, k in quiet_tasks if n == "dialer.hangup_call"]
    assert h and h[0][0] == "telnyx", h


def test_pulse_sends_the_whole_batch(dial):
    from apps.campaigns.models import Campaign, CampaignContact
    from apps.campaigns.pacer import pace
    from apps.common.utils import phone_hash
    from apps.contacts.models import Contact

    c = dial["campaign"]
    Campaign.unfiltered.filter(pk=c.pk).update(
        dial_mode="pulse",
        dial_batch_size=20,
        dial_interval_seconds=30,
        cps_limit=5,
        max_concurrent_channels=50,
    )
    for i in range(30):
        n = f"+1212556{i:04d}"
        ct = Contact.objects.create(
            organization=dial["org"],
            contact_list=dial["contact"].contact_list,
            phone_e164=n,
            phone_hash=phone_hash(n),
        )
        CampaignContact.objects.create(organization=dial["org"], campaign=c, contact=ct)
    got = 0
    with freeze_time("2026-08-12 15:00:00", tick=True):
        import time

        for _ in range(4):
            got += pace(Campaign.unfiltered.select_related("organization").get(pk=c.pk))[
                "dispatched"
            ]
            time.sleep(1)
    assert got == 20, f"batch of 20 sent {got}"


def test_future_job_start_now_waits(redis_client):
    c, _ = create(schedule_start="2026-08-15T15:00:00Z", start_now=True)
    assert c.status != "running"


def test_saved_scheduled_job_starts_at_its_time(redis_client):
    from apps.campaigns.tasks import promote_scheduled

    c, _ = create(schedule_start="2026-08-12T15:30:00Z", start_now=True)
    with freeze_time("2026-08-12 16:00:00"):
        promote_scheduled.run()
    c.refresh_from_db()
    assert c.status == "running", c.status


def test_two_people_in_one_list_can_be_erased(dial):
    from apps.common.utils import phone_hash
    from apps.contacts.models import Contact
    from apps.contacts.tasks import erase_number

    n = "+12125550177"
    Contact.objects.create(
        organization=dial["org"],
        contact_list=dial["contact"].contact_list,
        phone_e164=n,
        phone_hash=phone_hash(n),
    )
    erase_number.run(str(dial["org"].pk), dial["number"])
    erase_number.run(str(dial["org"].pk), n)


def test_opt_out_renews_an_expired_block(dial):
    from apps.compliance.models import DNCEntry
    from apps.compliance.services import is_dialable, record_opt_out

    DNCEntry.objects.create(
        organization=dial["org"],
        phone_hash=dial["contact"].phone_hash,
        reason="internal_dnc",
        expires_at=timezone.now() - dt.timedelta(days=1),
    )
    record_opt_out(dial["org"].pk, dial["number"])
    assert is_dialable(dial["org"].pk, dial["campaign"], dial["contact"])[0] is False


def test_owner_cannot_move_employee_into_other_org(db):
    from apps.accounts.models import Organization, User
    from apps.accounts.views import EmployeeViewSet

    a = Organization.objects.create(name="A", slug="a")
    b = Organization.objects.create(name="B", slug="b")
    boss = User.objects.create_user(
        username="boss", password="x", organization=a, role="owner"
    )
    emp = User.objects.create_user(
        username="emp", password="x", organization=a, role="operator"
    )
    r = APIRequestFactory().patch(
        "/x", {"organization": str(b.pk), "role": "owner"}, format="json"
    )
    r.organization = a
    force_authenticate(r, user=boss)
    resp = EmployeeViewSet.as_view({"patch": "partial_update"})(r, pk=str(emp.pk))
    emp.refresh_from_db()
    assert emp.organization_id == a.pk, (resp.status_code, emp.role)


def test_speed_returns_after_throttle(dial):
    from apps.campaigns.models import Campaign
    from apps.campaigns.tasks import recover_throttled

    q = Campaign.unfiltered.filter(pk=dial["campaign"].pk)
    q.update(cps_limit=8)
    for _ in range(3):
        q.update(status="throttled", updated_at=timezone.now() - dt.timedelta(minutes=5))
        recover_throttled.run(1)
    assert q.get().cps_limit == 8, q.get().cps_limit


def test_opt_out_fallback_retries(monkeypatch):
    from apps.telephony.tasks import record_opt_out_task as t

    assert getattr(
        t, "autoretry_for", None
    ), "max_retries is set but nothing ever triggers a retry"


def test_caller_id_daily_cap(dial, provider):
    from apps.campaigns.models import CallerID

    CallerID.unfiltered.filter(pk=dial["campaign"].caller_id_id).update(
        daily_call_cap=1, calls_today=5, calls_today_date=timezone.localdate()
    )
    run_dispatch(dial)
    assert not provider.dialled


def test_empty_wallet_blocks(dial, provider, settings):
    settings.WALLET_BILLING_ENABLED = True
    from apps.campaigns.models import Wallet

    Wallet.objects.create(organization=dial["org"], balance=0)
    run_dispatch(dial)
    assert not provider.dialled


def test_campaign_only_block_not_lost_through_cache(dial):
    import uuid

    from apps.campaigns.models import Campaign
    from apps.compliance.models import DNCEntry
    from apps.compliance.services import is_dialable

    a = dial["campaign"]
    b = Campaign.unfiltered.get(pk=a.pk)
    b.id = uuid.uuid4()
    b._state.adding = True
    b.save()
    DNCEntry.objects.create(
        organization=dial["org"],
        phone_hash=dial["contact"].phone_hash,
        reason="internal_dnc",
        scope_campaign=a,
    )
    is_dialable(dial["org"].pk, b, dial["contact"])
    assert is_dialable(dial["org"].pk, a, dial["contact"])[0] is False


# --- dialling once --------------------------------------------------------
def stuck_row(d, **kw):
    from apps.campaigns.models import CampaignContact

    CampaignContact.unfiltered.filter(pk=d["row"].pk).update(
        **{"claimed_at": timezone.now() - dt.timedelta(minutes=20), **kw}
    )


def age(call, minutes, **kw):
    from apps.telephony.models import CallLog

    CallLog.unfiltered.filter(pk=call.pk).update(
        created_at=timezone.now() - dt.timedelta(minutes=minutes), **kw
    )


def sweep(monkeypatch, fetch):
    import apps.dialer.providers as providers_pkg
    from apps.dialer.providers.telnyx import TelnyxAdapter
    from apps.telephony import tasks

    class Remote(TelnyxAdapter):
        def __init__(self):
            pass

        def fetch_call(self, sid):
            return fetch()

    monkeypatch.setattr(providers_pkg, "get_provider", lambda *_: Remote())
    return tasks.sweep_stuck_calls.run()


@pytest.mark.parametrize("error", ["read", "cut"])
def test_no_answer_from_carrier_does_not_dial_through_the_second(
    dial, monkeypatch, settings, error
):
    import requests
    from urllib3.exceptions import ProtocolError

    from apps.dialer import routing
    from apps.dialer.providers import telnyx

    exc = (
        requests.ReadTimeout()
        if error == "read"
        else requests.ConnectionError(ProtocolError("reset"))
    )

    def post(*a, **k):
        raise exc

    monkeypatch.setattr(telnyx.requests, "post", post)
    settings.TELNYX_API_KEY = "k"
    settings.TELNYX_CONNECTION_ID = "c"
    settings.TELNYX_ACCOUNT_SID = "a"
    second = FakeProvider()
    monkeypatch.setattr(
        routing,
        "get_provider",
        lambda n: telnyx.TelnyxAdapter() if n == "twilio" else second,
    )
    run_dispatch(dial)
    dial["row"].refresh_from_db()
    assert not second.requests
    assert dial["row"].state == "failed"


def test_stopped_row_is_left_alone(dial, provider):
    from apps.campaigns.models import CampaignContact

    CampaignContact.unfiltered.filter(pk=dial["row"].pk).update(state="exhausted")
    run_dispatch(dial)
    dial["row"].refresh_from_db()
    assert not provider.requests and dial["row"].state == "exhausted"


def test_sweep_keeps_call_open_when_carrier_cannot_be_asked(dial, monkeypatch):
    c = calls(dial, status="in_progress")
    age(c, 60)

    def down():
        raise RuntimeError("api down")

    assert sweep(monkeypatch, down)["calls"] == 0
    age(c, 5 * 60)
    assert sweep(monkeypatch, down)["calls"] == 1


def test_sweep_closes_calls_the_carrier_finished_or_forgot(dial, monkeypatch):
    from apps.telephony.models import CallLog

    a = calls(dial, status="in_progress")
    age(a, 20)
    assert (
        sweep(monkeypatch, lambda: {"status": "completed", "duration": "9"})["calls"] == 1
    )
    a.refresh_from_db()
    assert (a.status, a.duration_seconds) == ("completed", 9)
    b = calls(dial, status="ringing", provider_call_sid="CA2")
    age(b, 20)
    sweep(monkeypatch, dict)
    assert CallLog.unfiltered.get(pk=b.pk).status == "failed"


def test_sweep_requeues_only_rows_never_dialled(dial, monkeypatch, quiet_tasks):
    stuck_row(dial)
    assert sweep(monkeypatch, dict)["queue_rows_released"] == 1
    then = timezone.now() - dt.timedelta(minutes=20)
    c = calls(dial, status="completed", ended_at=then)
    stuck_row(dial, state="dialing", last_attempt_at=then)
    quiet_tasks.clear()
    assert sweep(monkeypatch, dict)["queue_rows_released"] == 0
    assert ("telephony.finalise_call", (str(c.pk), "completed")) in [
        (n, a) for n, a, k in quiet_tasks
    ]


def test_dial_with_unknown_outcome_is_not_repeated(dial, monkeypatch):
    c = calls(dial, status="queued", provider_call_sid="pending:x")
    age(c, 20)
    stuck_row(dial)
    sweep(monkeypatch, dict)
    c.refresh_from_db()
    dial["row"].refresh_from_db()
    assert (c.status, dial["row"].state, dial["row"].attempts) == ("failed", "failed", 1)


def test_repeated_close_out_does_not_touch_a_newer_call(dial):
    from apps.telephony.tasks import finalise_call

    old = calls(dial, status="completed")
    age(old, 30)
    calls(dial, status="in_progress", provider_call_sid="CA2")
    finalise_call.run(str(old.pk), "completed")
    dial["row"].refresh_from_db()
    assert dial["row"].state == "dialing"


# --- speed ----------------------------------------------------------------
def test_ramp_can_send_more_than_one_a_second(redis_client):
    from types import SimpleNamespace

    from apps.campaigns.pacer import _count_released, _dial_mode_allowance

    c = SimpleNamespace(
        pk="r", dial_mode="ramp", dial_batch_size=100, dial_interval_seconds=20
    )
    total = 0
    for _ in range(25):
        n = _dial_mode_allowance(c, 1000)
        _count_released(c, n)
        total += n
    assert total == 100


def test_throttled_campaign_slows_then_recovers(dial, redis_client):
    from apps.campaigns.pacer import current_cps, slow_down
    from apps.common.redis_clients import Keys, counters_redis

    c = dial["campaign"]
    c.cps_limit = 8
    c.organization.max_cps = 50
    full = current_cps(c)
    slow_down(c.pk)
    assert current_cps(c) == max(1.0, full / 2)
    assert 0 < counters_redis().ttl(Keys.slowdown(c.pk)) <= 600
    counters_redis().delete(Keys.slowdown(c.pk))
    assert current_cps(c) == full


def test_org_lines_are_shared_and_released(redis_client):
    from apps.dialer.limits import ChannelSemaphore, trim_org_channels

    a = ChannelSemaphore("a", 5, org_id="o", org_limit=2)
    b = ChannelSemaphore("b", 5, org_id="o", org_limit=2)
    assert a.acquire("1") and b.acquire("2") and not b.acquire("3")
    a.rename("1", "CA1")
    a.release("CA1")
    assert b.acquire("3")
    assert trim_org_channels("o", {"2"}, min_age=-5) == 1
    assert a.available() == 1


# --- speech, billing, contacts --------------------------------------------
def test_speech_is_served_through_the_app(settings, client, monkeypatch):
    import io

    from botocore.response import StreamingBody

    from apps.common import storage
    from apps.ivr.runtime import _speech_url

    settings.AWS_S3_ENDPOINT_URL = "http://minio:9000"
    settings.PUBLIC_BASE_URL = "https://x.example"
    asked = []

    class S3:
        def get_object(self, Bucket, Key):  # noqa: N803 - boto3's names
            asked.append(Key)
            return {"Body": StreamingBody(io.BytesIO(b"mp3"), 3), "ContentLength": 3}

    monkeypatch.setattr(storage, "s3_client", S3)
    url = _speech_url("org/a b.mp3")
    assert url.startswith("https://x.example/webhooks/media/speech/")
    path = url.removeprefix("https://x.example")
    r = client.get(path)
    assert b"".join(r.streaming_content) == b"mp3" and asked == ["org/a b.mp3"]
    assert client.get(path[:-3] + "zz/").status_code == 404


def test_finished_call_is_charged_once(dial, settings):
    from decimal import Decimal

    from apps.campaigns.billing import charge_call
    from apps.campaigns.models import Tariff, Wallet

    w = Wallet.objects.create(organization=dial["org"], balance=10)
    for prefix, rate in (("+1", "1"), (dial["number"][:5], "0.60"), ("+44", "9")):
        Tariff.objects.create(
            organization=dial["org"],
            name=prefix,
            prefix=prefix,
            per_minute=rate,
            connect_fee="0.05",
            increment_seconds=30,
        )
    c = calls(dial, status="completed", duration_seconds=31)
    assert charge_call(c) is None  # off by default
    settings.WALLET_BILLING_ENABLED = True
    charge_call(c)
    charge_call(c)
    w.refresh_from_db()
    assert w.balance == Decimal("9.35")


def test_changing_a_number_keeps_do_not_call_checks_working(dial):
    from apps.common.utils import phone_hash
    from apps.contacts.serializers import ContactSerializer

    r = APIRequestFactory().patch("/x")
    r.data = {}
    s = ContactSerializer(
        dial["contact"],
        data={"phone_e164": "+12125550188"},
        partial=True,
        context={"request": r},
    )
    s.is_valid(raise_exception=True)
    assert s.save().phone_hash == phone_hash("+12125550188")


def test_adding_the_same_number_twice_is_refused_politely(dial, settings):
    from rest_framework.test import APIClient

    from apps.accounts.models import User

    settings.TENANCY_STRICT = False
    api = APIClient()
    api.force_authenticate(
        User.objects.create_user(
            username="o", password="x", organization=dial["org"], role="owner"
        )
    )
    body = {
        "contact_list": str(dial["contact"].contact_list_id),
        "phone_e164": "+12125550166",
    }
    assert api.post("/api/v1/contacts/", body, format="json").status_code == 201
    assert api.post("/api/v1/contacts/", body, format="json").status_code == 400


def test_unused_rate_is_given_back(redis_client):
    from apps.dialer.limits import TokenBucket

    bucket = TokenBucket("bucket:t", 5)
    granted = bucket.take(5)
    bucket.give_back(granted)
    assert bucket.take(5) == granted


def test_pacer_stops_at_an_empty_wallet(dial, settings):
    from apps.campaigns.models import Campaign
    from apps.campaigns.pacer import pace

    settings.WALLET_BILLING_ENABLED = True
    campaign = Campaign.unfiltered.get(pk=dial["campaign"].pk)
    assert pace(campaign)["reason"] == "wallet_empty"
