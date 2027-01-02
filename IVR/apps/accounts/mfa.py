"""
Two-step sign-in: a six-digit code from an authenticator app (TOTP, RFC 6238).

Sign-in is two requests. The first checks the name and code or password and
answers with a *challenge*: a short-lived signed note saying "this person passed
step one". It is not a session and opens nothing. The second sends it back with
the six digits, and only that one returns a session token.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

from django.conf import settings
from django.core.signing import BadSignature, TimestampSigner
from django.db import transaction

STEP_SECONDS = 30
DIGITS = 6
#: Long enough to install an app and scan a code for the first time.
CHALLENGE_MAX_AGE = 15 * 60


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(
        base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, *, after: int = 0) -> int | None:
    """
    The time step `code` belongs to, or None.

    One step either side is accepted for phones with a slow clock. Steps up to
    `after` are refused, so a code seen over a shoulder cannot be used again.
    """
    now = int(time.time()) // STEP_SECONDS
    found = None
    for step in (now - 1, now, now + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            found = step
    return found if found is not None and found > after else None


def otpauth_uri(user, secret: str) -> str:
    issuer = settings.MFA_ISSUER
    label = quote(f"{issuer}:{user.get_username()}")
    return f"otpauth://totp/{label}?{urlencode({'secret': secret, 'issuer': issuer})}"


# --- storage ---------------------------------------------------------------
# Encrypted with a key derived from DJANGO_SECRET_KEY, so a copied database
# alone cannot produce codes. Changing that key therefore means everyone sets
# up two-step sign-in again; see `user_secret`.


def _box(key: str):
    from nacl.secret import SecretBox

    return SecretBox(hashlib.sha256(b"ivr.mfa:" + key.encode()).digest())


def _seal(secret: str) -> str:
    return base64.b64encode(_box(settings.SECRET_KEY).encrypt(secret.encode())).decode()


def user_secret(user) -> str | None:
    """The stored secret, or None if there is none or it can no longer be read."""
    from nacl.exceptions import CryptoError

    if not user.mfa_secret:
        return None
    try:
        return _box(settings.SECRET_KEY).decrypt(
            base64.b64decode(user.mfa_secret)
        ).decode()
    except (CryptoError, binascii.Error, ValueError):
        return None


# --- the two steps ---------------------------------------------------------


def _signer() -> TimestampSigner:
    return TimestampSigner(salt="ivr.mfa-challenge")


def _fingerprint(user) -> str:
    return hashlib.sha256(user.password.encode()).hexdigest()[:16]


def begin(user) -> dict:
    """What the sign-in screen needs for step two."""
    body = {
        "challenge": _signer().sign(f"{user.pk}:{_fingerprint(user)}"),
        "is_superuser": user.is_superuser,
    }
    if user.mfa_enabled and user.mfa_secret:
        return {"mfa": "verify", **body}

    secret = new_secret()
    user.mfa_secret = _seal(secret)
    user.mfa_last_step = 0
    user.save(update_fields=["mfa_secret", "mfa_last_step"])
    return {"mfa": "setup", **body, "secret": secret,
            "otpauth_uri": otpauth_uri(user, secret)}


def user_for_challenge(challenge: str):
    """The person who passed step one, or None if the note is bad or too old."""
    from django.core.exceptions import ValidationError

    from apps.accounts.models import User

    try:
        payload = _signer().unsign(challenge, max_age=CHALLENGE_MAX_AGE)
    except BadSignature:  # also covers an expired one
        return None
    user_id, _, fingerprint = payload.partition(":")
    try:
        user = User.objects.get(pk=user_id)
    except (User.DoesNotExist, ValueError, ValidationError):
        return None
    if not user.is_active or _fingerprint(user) != fingerprint:
        return None
    return user


def finish(user, code: str) -> bool:
    """Check the six digits. The first correct ones also switch two-step on."""
    from apps.accounts.models import User

    with transaction.atomic():
        # Locked, so two requests cannot both use one code.
        locked = User.objects.select_for_update().get(pk=user.pk)
        secret = user_secret(locked)
        if secret is None:
            return False
        step = matching_step(secret, code, after=locked.mfa_last_step)
        if step is None:
            return False
        locked.mfa_enabled = True
        locked.mfa_last_step = step
        locked.save(update_fields=["mfa_enabled", "mfa_last_step"])
    return True


def reset(user) -> None:
    """Forget the authenticator. The next sign-in sets up a new one."""
    user.mfa_enabled = False
    user.mfa_secret = ""
    user.mfa_last_step = 0
    user.save(update_fields=["mfa_enabled", "mfa_secret", "mfa_last_step"])
