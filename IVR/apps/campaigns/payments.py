"""
Wallet top-ups through a payment company's own checkout page.

Card details never reach this system: the customer pays on the provider's page,
the provider then calls our webhook, and only that signed call adds credit.
Coming back to the portal after paying proves nothing and credits nothing.

Two providers are supported, chosen with PAYMENT_PROVIDER: `stripe` or
`paystack` (cards and M-Pesa in Kenya). Off until one is configured.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from decimal import Decimal

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.campaigns.models import TopUp, Wallet, WalletEntry

logger = logging.getLogger("ivr.billing")

#: Currencies counted in hundredths by both providers. Others (JPY, UGX) are
#: not, and getting that wrong charges a hundred times too much.
CURRENCIES = {"USD", "EUR", "GBP", "KES", "NGN", "GHS", "ZAR"}
STRIPE_MAX_SKEW_SECONDS = 300


class PaymentError(Exception):
    """The provider could not open a checkout page."""


def _stripe_checkout(topup, email: str) -> tuple[str, str]:
    data = {
        "mode": "payment",
        "client_reference_id": str(topup.pk),
        "success_url": f"{settings.PUBLIC_BASE_URL}/wallet?topup=done",
        "cancel_url": f"{settings.PUBLIC_BASE_URL}/wallet?topup=cancelled",
        "line_items[0][quantity]": 1,
        "line_items[0][price_data][currency]": topup.currency.lower(),
        "line_items[0][price_data][unit_amount]": _cents(topup.amount),
        "line_items[0][price_data][product_data][name]": "Calling credit",
    }
    if email:
        data["customer_email"] = email
    body = _post(
        "https://api.stripe.com/v1/checkout/sessions", data=data,
        headers={"Authorization": f"Bearer {settings.STRIPE_SECRET_KEY}",
                 "Idempotency-Key": str(topup.pk)},
    )
    return body["url"], body["id"]


def _paystack_checkout(topup, email: str) -> tuple[str, str]:
    email = email or settings.SUPPORT_EMAIL
    if not email:
        raise PaymentError("Add an email address to your account first.")
    body = _post(
        "https://api.paystack.co/transaction/initialize",
        json={"email": email, "amount": _cents(topup.amount),
              "currency": topup.currency, "reference": str(topup.pk),
              "callback_url": f"{settings.PUBLIC_BASE_URL}/wallet?topup=done"},
        headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"},
    )
    return body["data"]["authorization_url"], body["data"]["reference"]


def _cents(amount: Decimal) -> int:
    return int(amount * 100)


def _post(url: str, **kwargs) -> dict:
    try:
        answer = requests.post(url, timeout=15, **kwargs)
        body = answer.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("payment provider unreachable",
                       extra={"error": exc.__class__.__name__})
        raise PaymentError("The payment service did not answer. Try again.") from None
    if not answer.ok:
        logger.error("payment provider refused",
                     extra={"status": answer.status_code, "answer": str(body)[:500]})
        raise PaymentError("The payment service refused the request.")
    return body


def _stripe_event(headers, body: bytes) -> dict | None:
    """The paid top-up in a Stripe call, `{}` for other news, None if not genuine."""
    parts = [p.split("=", 1) for p in headers.get("Stripe-Signature", "").split(",")
             if "=" in p]
    stamp = next((v for k, v in parts if k.strip() == "t"), "")
    if not stamp.isdigit() or abs(time.time() - int(stamp)) > STRIPE_MAX_SKEW_SECONDS:
        return None
    expected = hmac.new(settings.STRIPE_WEBHOOK_SECRET.encode(),
                        stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected.encode(), v.encode())
               for k, v in parts if k.strip() == "v1"):
        return None
    event = json.loads(body)
    session = event["data"]["object"]
    if (event["type"] not in {"checkout.session.completed",
                              "checkout.session.async_payment_succeeded"}
            or session.get("payment_status") != "paid"):
        return {}
    return {"topup": session.get("client_reference_id"),
            "cents": session["amount_total"], "currency": session["currency"]}


def _paystack_event(headers, body: bytes) -> dict | None:
    expected = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), body,
                        hashlib.sha512).hexdigest()
    given = headers.get("X-Paystack-Signature", "")
    if not hmac.compare_digest(expected.encode(), given.encode()):
        return None
    event = json.loads(body)
    data = event.get("data") or {}
    if event.get("event") != "charge.success" or data.get("status") != "success":
        return {}
    return {"topup": data["reference"], "cents": data["amount"],
            "currency": data["currency"]}


PROVIDERS = {
    "stripe": (_stripe_checkout, _stripe_event,
               ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET")),
    "paystack": (_paystack_checkout, _paystack_event, ("PAYSTACK_SECRET_KEY",)),
}


def configured(name: str) -> bool:
    """Every key is present. An empty key would let anyone sign a fake payment."""
    return name in PROVIDERS and all(getattr(settings, k) for k in PROVIDERS[name][2])


def ready() -> bool:
    return configured(settings.PAYMENT_PROVIDER)


def start(organization, amount: Decimal, user=None) -> str:
    """Open a checkout page for `amount` and return its address."""
    wallet, _ = Wallet.objects.unscoped().get_or_create(organization=organization)
    if wallet.currency not in CURRENCIES:
        raise PaymentError(f"Top-ups in {wallet.currency} are not supported.")
    topup = TopUp.objects.create(
        organization=organization, wallet=wallet, amount=amount,
        currency=wallet.currency, provider=settings.PAYMENT_PROVIDER, created_by=user,
    )
    checkout = PROVIDERS[topup.provider][0]
    url, topup.provider_ref = checkout(topup, getattr(user, "email", ""))
    topup.save(update_fields=["provider_ref", "updated_at"])
    return url


def read_event(provider: str, headers, body: bytes) -> dict | None:
    return PROVIDERS[provider][1](headers, body)


def credit(provider: str, topup_id, cents: int, currency: str) -> bool:
    """
    Put a paid top-up in the wallet. Safe to repeat: providers send news twice.

    The amount must be exactly what was asked for. Anything else is left for a
    person to look at rather than guessed at.
    """
    from django.core.exceptions import ValidationError

    from apps.common import notify

    with transaction.atomic():
        try:
            topup = (
                TopUp.objects.unscoped().select_for_update()
                .filter(pk=topup_id, provider=provider).first()
            )
        except (ValidationError, ValueError):
            topup = None
        if topup is None:
            logger.error("payment for an unknown top-up", extra={"topup": str(topup_id)})
            return False
        if topup.paid_at:
            return False
        if cents != _cents(topup.amount) or currency.upper() != topup.currency:
            logger.error("payment does not match its top-up",
                         extra={"topup": str(topup.pk), "cents": cents,
                                "paid_currency": currency})
            notify.telegram(f"⚠️ Payment {topup.pk} does not match what was asked for. "
                            "No credit was added; check it with the payment company.")
            return False

        wallet = Wallet.objects.unscoped().select_for_update().get(pk=topup.wallet_id)
        WalletEntry.objects.create(
            organization_id=topup.organization_id, wallet=wallet,
            kind=WalletEntry.Kind.TOPUP, amount=topup.amount,
            description=f"Top-up by {provider.title()}",
        )
        wallet.balance += topup.amount
        wallet.save(update_fields=["balance", "updated_at"])
        topup.paid_at = timezone.now()
        topup.save(update_fields=["paid_at", "updated_at"])

        paid = f"{topup.currency} {topup.amount:.2f}"
        notify.telegram(f"💳 {topup.organization.name} topped up {paid}")
        if topup.created_by:
            notify.email(
                topup.created_by.email, f"Payment received: {paid}",
                f"We received your payment of {paid}.\n"
                f"Your wallet balance is now {topup.currency} {wallet.balance:.2f}.\n"
                f"Reference: {topup.pk}",
            )
    return True
