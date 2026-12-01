"""
Autostop: stop a campaign on its own after too many calls in a row fail to
reach anyone — a dead caller ID or a down carrier, the kind of fault that
otherwise dials the whole list to nothing before a human notices.
"""

import datetime as dt

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.accounts.models import Organization, User
from apps.campaigns.models import CallerID, Campaign
from apps.campaigns.pacer import record_outcome_for_autostop
from apps.campaigns.quickdial import QuickDialView
from apps.campaigns.services import start, stop
from apps.common.enums import CampaignStatus
from apps.common.redis_clients import Keys, counters_redis
from apps.ivr.models import IVRFlow, IVRFlowVersion

pytestmark = pytest.mark.django_db


def organisation(*, with_list: bool = False):
    org = Organization.objects.create(name="Acme", slug="acme")
    caller = CallerID.unfiltered.create(
        organization=org, phone_e164="+12135550100", provider="telnyx"
    )
    flow = IVRFlow.objects.create(organization=org, name="F")
    version = IVRFlowVersion.objects.create(
        organization=org, flow=flow, version=1, is_published=True,
        definition={"schema_version": "1.0", "entry": "bye",
                    "nodes": {"bye": {"type": "hangup"}}},
    )
    campaign = Campaign.objects.create(
        organization=org, name="C", flow_version=version, caller_id=caller,
        status=CampaignStatus.RUNNING,
    )
    if with_list:
        from apps.common.utils import phone_hash
        from apps.contacts.models import Contact, ContactList

        contact_list = ContactList.objects.create(organization=org, name="L")
        number = "+254700000123"
        Contact.objects.create(
            organization=org, contact_list=contact_list,
            phone_e164=number, phone_hash=phone_hash(number),
        )
        campaign.contact_lists.add(contact_list)
    return org, campaign


# --- the counter itself ------------------------------------------------

def test_off_by_default(redis_client):
    _org, campaign = organisation()
    assert campaign.autostop_after_failures is None

    for _ in range(50):
        record_outcome_for_autostop(campaign, failed=True)

    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.RUNNING, (
        "a campaign with no autostop set must never be stopped by it"
    )


def test_stops_after_the_threshold_in_a_row(redis_client):
    _org, campaign = organisation()
    campaign.autostop_after_failures = 3
    campaign.save(update_fields=["autostop_after_failures"])

    record_outcome_for_autostop(campaign, failed=True)
    record_outcome_for_autostop(campaign, failed=True)
    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.RUNNING, "two failures must not stop it yet"

    record_outcome_for_autostop(campaign, failed=True)
    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.STOPPED
    assert "3 calls in a row" in campaign.pause_reason


def test_a_success_in_between_resets_the_count(redis_client):
    _org, campaign = organisation()
    campaign.autostop_after_failures = 3
    campaign.save(update_fields=["autostop_after_failures"])

    record_outcome_for_autostop(campaign, failed=True)
    record_outcome_for_autostop(campaign, failed=True)
    record_outcome_for_autostop(campaign, failed=False)  # someone answered
    record_outcome_for_autostop(campaign, failed=True)
    record_outcome_for_autostop(campaign, failed=True)

    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.RUNNING, (
        "a success in between must break the streak, not just delay the stop"
    )


def test_restarting_a_stopped_campaign_clears_the_old_streak(redis_client):
    _org, campaign = organisation(with_list=True)
    campaign.autostop_after_failures = 3
    campaign.save(update_fields=["autostop_after_failures"])

    record_outcome_for_autostop(campaign, failed=True)
    record_outcome_for_autostop(campaign, failed=True)
    # Two failures recorded but not yet stopped; the campaign is paused for
    # an unrelated reason and then resumed — the streak must not carry over.
    campaign.refresh_from_db()
    stop(campaign)
    campaign.status = CampaignStatus.DRAFT
    campaign.scheduled_start = None
    campaign.save(update_fields=["status", "scheduled_start"])
    start(campaign, force=True)

    assert counters_redis().get(Keys.consecutive_failures(campaign.pk)) is None


def test_the_portal_sees_why_it_stopped(redis_client):
    """pause_reason is what the Campaigns screen shows for a stopped job."""
    _org, campaign = organisation()
    campaign.autostop_after_failures = 1
    campaign.save(update_fields=["autostop_after_failures"])

    record_outcome_for_autostop(campaign, failed=True)

    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.STOPPED
    assert campaign.pause_reason  # shown verbatim in CampaignsPage.tsx


# --- validation ----------------------------------------------------------

def test_the_campaign_serializer_rejects_an_out_of_range_value():
    from apps.campaigns.serializers import CampaignSerializer

    org, _ = organisation()
    serializer = CampaignSerializer(
        data={"autostop_after_failures": 0}, partial=True,
        context={"organization": org},
    )
    assert not serializer.is_valid()
    assert "autostop_after_failures" in serializer.errors


# --- quick dial: run duration and autostop --------------------------------

def quick_dial(**extra):
    org = Organization.objects.create(name="Acme", slug="acme-qd")
    user = User.objects.create_user(
        username="jane", password="x", organization=org, role="owner"
    )
    caller = CallerID.unfiltered.create(
        organization=org, phone_e164="+12135550100", provider="telnyx"
    )
    request = APIRequestFactory().post(
        "/api/v1/quick-dial/",
        {
            "target_number": "+254700000123",
            "caller_id": str(caller.pk),
            "say_text": "Hello",
            **extra,
        },
        format="json",
    )
    request.organization = org
    force_authenticate(request, user=user)
    response = QuickDialView.as_view()(request)
    assert response.status_code < 300, response.data
    return Campaign.unfiltered.get(organization=org)


def test_run_duration_sets_a_scheduled_end():
    before = __import__("django.utils.timezone", fromlist=["now"]).now()
    campaign = quick_dial(run_duration_minutes=30)

    assert campaign.scheduled_end is not None
    assert campaign.scheduled_end - before >= dt.timedelta(minutes=29)
    assert campaign.scheduled_end - before <= dt.timedelta(minutes=31)


def test_no_run_duration_means_no_limit():
    campaign = quick_dial()

    assert campaign.scheduled_end is None


def test_autostop_can_be_set_from_a_job():
    campaign = quick_dial(autostop_after_failures=5)

    assert campaign.autostop_after_failures == 5


def test_autostop_out_of_range_is_rejected():
    org = Organization.objects.create(name="Acme", slug="acme-qd2")
    user = User.objects.create_user(
        username="jane", password="x", organization=org, role="owner"
    )
    caller = CallerID.unfiltered.create(
        organization=org, phone_e164="+12135550100", provider="telnyx"
    )
    request = APIRequestFactory().post(
        "/api/v1/quick-dial/",
        {"target_number": "+254700000123", "caller_id": str(caller.pk),
         "say_text": "Hello", "autostop_after_failures": 0},
        format="json",
    )
    request.organization = org
    force_authenticate(request, user=user)
    response = QuickDialView.as_view()(request)
    assert response.status_code == 400
