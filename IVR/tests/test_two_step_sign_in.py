"""Two-step sign-in: nobody gets a session from a name and code alone."""

import time

import pytest
from rest_framework.test import APIClient

from apps.accounts import mfa
from apps.accounts.models import Role, User
from apps.accounts.views import CODE_LENGTH, LOGIN_MAX_ATTEMPTS

pytestmark = pytest.mark.django_db

PASSWORD = "ABCD2346"  # noqa: S105


@pytest.fixture(autouse=True)
def still_clock(monkeypatch):
    """A test that crossed a 30-second boundary would see a different code."""
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)


@pytest.fixture
def person(organization):
    return User.objects.create_user(
        "jane", "jane@example.com", PASSWORD, organization=organization,
        role=Role.OWNER,
    )


def step_one(username="jane", password=PASSWORD):
    return APIClient().post("/api/v1/auth/login/",
                            {"username": username, "password": password}, format="json")


def step_two(challenge, code):
    return APIClient().post("/api/v1/auth/mfa/",
                            {"challenge": challenge, "code": code}, format="json")


def code_now(secret, offset=0):
    return mfa.code_at(secret, int(time.time()) // mfa.STEP_SECONDS + offset)


def enrol(offset=-1):
    """Set up with the previous code, leaving the current one unused."""
    first = step_one().json()
    answer = step_two(first["challenge"], code_now(first["secret"], offset))
    assert answer.status_code == 200
    return first["secret"], answer.json()


def signed_in(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def test_codes_match_the_published_standard():
    """RFC 6238 appendix B, shortened to six digits."""
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert mfa.code_at(secret, 59 // 30) == "287082"
    assert mfa.code_at(secret, 1111111109 // 30) == "081804"
    assert mfa.code_at(secret, 20000000000 // 30) == "353130"


def test_the_right_password_alone_gives_no_session(person):
    body = step_one().json()
    assert body["mfa"] == "setup"
    assert "token" not in body
    assert signed_in(body["challenge"]).get("/api/v1/me/").status_code in (401, 403)


def test_first_sign_in_sets_up_and_the_next_asks_for_a_code(person):
    secret, body = enrol()
    assert signed_in(body["token"]).get("/api/v1/me/").status_code == 200

    again = step_one().json()
    assert again["mfa"] == "verify"
    assert "secret" not in again
    assert step_two(again["challenge"], code_now(secret)).status_code == 200


def test_a_code_works_once(person):
    secret, _ = enrol(offset=0)
    again = step_one().json()
    assert step_two(again["challenge"], code_now(secret)).status_code == 401


def test_wrong_and_strange_codes_are_refused(person):
    challenge = step_one().json()["challenge"]
    for code in ("000000", "", "١٢٣٤٥٦", None, ["1"]):
        assert step_two(challenge, code).status_code == 401
    person.refresh_from_db()
    assert not person.mfa_enabled


def test_guessing_locks_and_step_one_does_not_unlock(person):
    secret, _ = enrol()
    for _ in range(LOGIN_MAX_ATTEMPTS):
        assert step_two(step_one().json()["challenge"], "000000").status_code == 401
    assert step_two(step_one().json()["challenge"], code_now(secret)).status_code == 429


def test_a_challenge_expires_and_cannot_be_forged(person, monkeypatch):
    first = step_one().json()
    assert step_two("nonsense", "123456").json()["error"]["code"] == "challenge_expired"
    monkeypatch.setattr(mfa, "CHALLENGE_MAX_AGE", -1)
    answer = step_two(first["challenge"], code_now(first["secret"]))
    assert answer.json()["error"]["code"] == "challenge_expired"


def test_a_new_access_code_kills_an_open_challenge(person):
    first = step_one().json()
    person.set_password("another1")
    person.save()
    assert step_two(first["challenge"], code_now(first["secret"])).status_code == 401


def test_a_flag_set_without_a_secret_does_not_lock_anyone_out(person):
    """The field existed, unused, before two-step sign-in did."""
    User.objects.filter(pk=person.pk).update(mfa_enabled=True)
    assert step_one().json()["mfa"] == "setup"


def test_the_secret_is_encrypted_and_never_returned(person):
    secret, body = enrol()
    person.refresh_from_db()
    assert secret not in person.mfa_secret
    admin = User.objects.create_superuser("root", "", "a-long-password")
    client = APIClient()
    client.force_authenticate(admin)
    row = client.get(f"/api/v1/platform/users/{person.pk}/").json()
    assert row["mfa_enabled"] is True
    assert "mfa_secret" not in row
    schema = client.get("/api/v1/platform/schema/").json()["resources"]
    users = next(r for r in schema if r["resource"] == "users")
    names = {f["name"] for f in users["fields"]}
    assert not names & {"password", "mfa_secret", "mfa_last_step"}


def test_an_owner_can_reset_a_lost_phone_in_their_own_organisation(person):
    _, body = enrol()
    owner = signed_in(body["token"])
    other = User.objects.create_user("sam", password=PASSWORD,
                                     organization=person.organization)
    User.objects.filter(pk=other.pk).update(mfa_enabled=True, mfa_secret="x")  # noqa: S106
    assert owner.post(f"/api/v1/employees/{other.pk}/reset-2fa/").status_code == 200
    other.refresh_from_db()
    assert (other.mfa_enabled, other.mfa_secret) == (False, "")

    stranger = User.objects.create_user("zed", password=PASSWORD)
    assert owner.post(f"/api/v1/employees/{stranger.pk}/reset-2fa/").status_code == 404


def test_it_can_be_made_optional_but_not_skipped_by_those_who_have_it(person, settings):
    settings.MFA_REQUIRED = False
    assert "token" in step_one().json()
    settings.MFA_REQUIRED = True
    enrol()
    settings.MFA_REQUIRED = False
    assert step_one().json()["mfa"] == "verify"


def test_new_access_codes_are_longer(person):
    _, body = enrol()
    made = signed_in(body["token"]).post(
        "/api/v1/employees/", {"username": "new", "first_name": "New"}, format="json"
    ).json()
    assert len(made["access_code"]) == CODE_LENGTH == 8


def test_the_reset_command(person):
    from django.core.management import call_command

    enrol()
    call_command("reset_2fa", "JANE")
    person.refresh_from_db()
    assert not person.mfa_enabled
