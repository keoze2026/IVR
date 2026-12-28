"""
Wallet billing: what a finished call costs, and whether there is credit to dial.

Everything here does nothing unless ``settings.WALLET_BILLING_ENABLED`` is on.
It is off by default because a wallet starts at zero, so turning it on before
topping up stops that organisation's calls.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from apps.campaigns.models import Tariff, Wallet, WalletEntry

logger = logging.getLogger("ivr.billing")


def wallet_allows(organization_id) -> bool:
    """Whether the organisation has credit to place another call."""
    if not settings.WALLET_BILLING_ENABLED:
        return True
    return Wallet.objects.unscoped().filter(
        organization_id=organization_id, balance__gt=0
    ).exists()


def tariff_for(organization_id, number: str) -> Tariff | None:
    """The active tariff with the longest prefix matching `number`."""
    digits = number.lstrip("+")
    matches = [
        t for t in Tariff.objects.unscoped().filter(
            organization_id=organization_id, is_active=True)
        if digits.startswith(t.prefix.strip().lstrip("+"))
    ]
    return max(matches, key=lambda t: len(t.prefix.strip().lstrip("+")), default=None)


def price(tariff: Tariff, seconds: int) -> Decimal:
    """Connect fee plus talk time, rounded up to the tariff's increment."""
    if seconds <= 0:
        return Decimal("0")
    step = max(1, tariff.increment_seconds)
    billed = -(-seconds // step) * step
    total = tariff.connect_fee + tariff.per_minute * billed / Decimal(60)
    return total.quantize(Decimal("0.0001"))


def charge_call(call) -> WalletEntry | None:
    """Take a finished call's price from the wallet. Safe to repeat: charges once."""
    if not settings.WALLET_BILLING_ENABLED:
        return None
    seconds = call.billable_seconds or call.duration_seconds
    if not seconds:
        return None

    tariff = tariff_for(call.organization_id, call.to_number)
    if tariff is None:
        logger.warning("call not billed: no tariff matches",
                       extra={"call": str(call.pk)})
        return None

    Wallet.objects.unscoped().get_or_create(organization_id=call.organization_id)
    with transaction.atomic():
        # The lock makes the "already charged?" check and the charge one step.
        wallet = (
            Wallet.objects.unscoped().select_for_update()
            .get(organization_id=call.organization_id)
        )
        if tariff.currency != wallet.currency:
            logger.error("call not billed: tariff and wallet currencies differ",
                         extra={"call": str(call.pk)})
            return None
        if WalletEntry.objects.unscoped().filter(
            call=call, kind=WalletEntry.Kind.CHARGE
        ).exists():
            return None
        amount = price(tariff, seconds)
        if not amount:
            return None
        entry = WalletEntry.objects.create(
            organization_id=call.organization_id,
            wallet=wallet,
            kind=WalletEntry.Kind.CHARGE,
            amount=-amount,
            description=f"Call, {seconds}s ({tariff.name})"[:255],
            call=call,
        )
        wallet.balance -= amount
        wallet.save(update_fields=["balance", "updated_at"])
    return entry
