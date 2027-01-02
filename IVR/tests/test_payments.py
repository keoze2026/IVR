"""Online top-ups: only a signed, matching, unrepeated payment adds credit."""

import hashlib
import hmac
import json
import time
from decimal import Decimal

import pytest
import requests
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.campaigns.models import TopUp, Wallet, WalletEntry

pytestmark = pytest.mark.django_db

URL = "/api/v1/payments/webhook"


@pytest.fixture
def owner(organization):
    return User.objects.create_user("jane", "jane@example.com", "x",
                                    organization=organization, role=Role.OWNER)


@pytest.fixture
def provider(settings, request):
    settings.PAYMENT_PROVIDER = request.param
    settings.STRIPE_SECRET_KEY = "key-one"  # noqa: S105
    settings.STRIPE_WEBHOOK_SECRET = "key-two"  # noqa: S105
    settings.PAYSTACK_SECRET_KEY = "key-three"  # noqa: S105
    return request.param


both = pytest.mark.parametrize("provider", ["stripe", "paystack"], indirect=True)


@pytest.fixture
def asked(monkeypatch):
    """A fake payment company; returns the requests it received."""
    seen = []

    class Answer:
        ok = True

        def json(self):
            return {"id": "cs_1", "url": "https://pay.example/1",
                    "data": {"authorization_url": "https://pay.example/1",
                             "reference": "r"}}

    def post(url, **kwargs):
        seen.append((url, kwargs))
        return Answer()

    monkeypatch.setattr(requests, "post", post)
    return seen


def topup(user, amount="25.50"):
    client = APIClient()
    client.force_authenticate(user)
    return client.post("/api/v1/wallet/topup/", {"amount": amount}, format="json")


def news(provider, row, *, cents=2550, currency="USD", key=None, age=0):
    if provider == "stripe":
        body = json.dumps({"type": "checkout.session.completed", "data": {"object": {
            "client_reference_id": str(row.pk), "payment_status": "paid",
            "amount_total": cents, "currency": currency.lower()}}})
        stamp = int(time.time()) - age
        sign = hmac.new((key or "key-two").encode(), f"{stamp}.{body}".encode(),
                        hashlib.sha256).hexdigest()
        headers = {"HTTP_STRIPE_SIGNATURE": f"t={stamp},v1={sign}"}
    else:
        body = json.dumps({"event": "charge.success", "data": {
            "reference": str(row.pk), "status": "success", "amount": cents,
            "currency": currency}})
        sign = hmac.new((key or "key-three").encode(), body.encode(),
                        hashlib.sha512).hexdigest()
        headers = {"HTTP_X_PAYSTACK_SIGNATURE": sign}
    return APIClient().post(f"{URL}/{provider}/", body,
                            content_type="application/json", **headers)


def balance():
    return Wallet.objects.unscoped().get().balance


@both
def test_paying_adds_credit_once(provider, owner, asked):
    answer = topup(owner)
    assert answer.json() == {"url": "https://pay.example/1"}
    _, sent = asked[0]
    amount = (sent["data"]["line_items[0][price_data][unit_amount]"]
              if provider == "stripe" else sent["json"]["amount"])
    assert amount == 2550
    row = TopUp.objects.unscoped().get()
    assert balance() == 0

    assert news(provider, row).status_code == 200
    assert news(provider, row).status_code == 200
    assert balance() == Decimal("25.50")
    entry = WalletEntry.objects.unscoped().get()
    assert (entry.kind, entry.amount) == ("topup", Decimal("25.50"))


@both
def test_a_forged_message_is_refused(provider, owner, asked):
    topup(owner)
    row = TopUp.objects.unscoped().get()
    assert news(provider, row, key="wrong").status_code == 403
    assert APIClient().post(f"{URL}/{provider}/", "{}",
                            content_type="application/json").status_code == 403
    assert balance() == 0


@both
@pytest.mark.parametrize("wrong", [{"cents": 100}, {"currency": "KES"}])
def test_the_wrong_amount_or_currency_adds_nothing(provider, owner, asked, wrong):
    topup(owner)
    assert news(provider, TopUp.objects.unscoped().get(), **wrong).status_code == 200
    assert balance() == 0


@pytest.mark.parametrize("provider", ["stripe"], indirect=True)
def test_an_old_stripe_message_cannot_be_replayed(provider, owner, asked):
    topup(owner)
    assert news(provider, TopUp.objects.unscoped().get(), age=3600).status_code == 403


def test_without_keys_nothing_is_accepted(settings, owner):
    """An empty key must not become a signature anyone can make."""
    settings.PAYMENT_PROVIDER = "paystack"
    settings.PAYSTACK_SECRET_KEY = ""
    assert topup(owner).status_code == 400
    wallet = Wallet.objects.create(organization=owner.organization)
    row = TopUp.objects.create(organization=owner.organization, wallet=wallet,
                               amount="25.50", currency="USD", provider="paystack")
    assert news("paystack", row, key="").status_code in (403, 404)
    assert balance() == 0
    assert APIClient().post(f"{URL}/other/").status_code == 404


@pytest.mark.parametrize("provider", ["stripe"], indirect=True)
def test_who_may_top_up_and_how_much(provider, owner, organization, asked):
    operator = User.objects.create_user("sam", password="x", organization=organization,
                                        role=Role.OPERATOR)
    assert topup(operator).status_code == 403
    for amount in ("-5", "0", "1", "5001", "10.001", "abc"):
        assert topup(owner, amount).status_code == 400
    assert not TopUp.objects.unscoped().exists()


@pytest.mark.parametrize("provider", ["stripe"], indirect=True)
def test_a_provider_that_is_down(provider, owner, monkeypatch):
    def down(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "post", down)
    assert topup(owner).status_code == 400
