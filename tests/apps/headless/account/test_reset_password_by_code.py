from http import HTTPStatus
from unittest.mock import ANY

import pytest

from allauth.account import app_settings
from allauth.account.authentication import get_authentication_records
from allauth.account.models import EmailAddress


@pytest.fixture(autouse=True)
def prbc_settings(settings_impacting_urls):
    with settings_impacting_urls(ACCOUNT_PASSWORD_RESET_BY_CODE_ENABLED=True):
        yield


@pytest.mark.parametrize("known_email", [True, False])
def test_validating_codes_by_get_is_limited(
    client, user, headless_reverse, known_email
):
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": user.email if known_email else "unknown@example.com",
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    for i in range(app_settings.PASSWORD_RESET_BY_CODE_MAX_ATTEMPTS + 1):
        resp = client.get(
            headless_reverse("headless:account:reset_password"),
            HTTP_X_PASSWORD_RESET_KEY=f"attempt{i}",
        )
        if i < app_settings.PASSWORD_RESET_BY_CODE_MAX_ATTEMPTS:
            expected_status = HTTPStatus.BAD_REQUEST
        else:
            expected_status = HTTPStatus.CONFLICT
        assert resp.status_code == expected_status
        if expected_status == HTTPStatus.BAD_REQUEST:
            assert resp.json()["errors"][0]["code"] == "incorrect_code"


@pytest.mark.parametrize("known_email", [True, False])
def test_incorrect_code_does_not_expose_password_errors(
    client, user, headless_reverse, known_email, settings
):
    settings.ACCOUNT_PREVENT_ENUMERATION = True
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={"email": user.email if known_email else "unknown@example.com"},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={"key": "wrong", "password": "abc"},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.BAD_REQUEST
    assert [error["code"] for error in resp.json()["errors"]] == ["incorrect_code"]


def test_validating_codes_by_get_limitation_carriers_over_to_post(
    client, user, headless_reverse
):
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": user.email,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    for i in range(app_settings.PASSWORD_RESET_BY_CODE_MAX_ATTEMPTS):
        resp = client.get(
            headless_reverse("headless:account:reset_password"),
            HTTP_X_PASSWORD_RESET_KEY=f"attempt{i}",
        )
        assert resp.status_code == HTTPStatus.BAD_REQUEST
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={
            "key": "wrong",
            "password": "a",
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.parametrize("login_on_password_reset", [False, True])
def test_password_reset_flow(
    client,
    user,
    mailoutbox,
    password_factory,
    settings,
    headless_reverse,
    get_last_password_reset_code,
    login_on_password_reset,
):
    settings.ACCOUNT_EMAIL_NOTIFICATIONS = True
    settings.ACCOUNT_LOGIN_ON_PASSWORD_RESET = login_on_password_reset

    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": user.email,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    code = get_last_password_reset_code(client, mailoutbox)
    password = password_factory()

    # Get token info
    resp = client.get(
        headless_reverse("headless:account:reset_password"),
        content_type="application/json",
        HTTP_X_PASSWORD_RESET_KEY=code,
    )
    assert resp.status_code == HTTPStatus.OK

    # Too simple password
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={
            "key": code,
            "password": "a",
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.BAD_REQUEST
    assert resp.json() == {
        "status": HTTPStatus.BAD_REQUEST,
        "errors": [
            {
                "code": "password_too_short",
                "message": "This password is too short. It must contain at least 6 characters.",
                "param": "password",
            }
        ],
    }

    assert len(mailoutbox) == 1

    # Success
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={
            "key": code,
            "password": password,
        },
        content_type="application/json",
    )
    assert (
        resp.status_code == HTTPStatus.OK
        if login_on_password_reset
        else HTTPStatus.UNAUTHORIZED
    )
    if login_on_password_reset:
        assert resp.json()["data"]["methods"] == [
            {
                "method": "password_reset",
                "at": ANY,
                "email": user.email,
            }
        ]
    else:
        assert get_authentication_records(resp.wsgi_request, user) == []

    user.refresh_from_db()
    assert user.check_password(password)
    assert len(mailoutbox) == 2  # The security notification

    # Try once more, shouldn't be allowed.
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={
            "key": code,
            "password": password,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.parametrize("confirm_by_get", [False, True])
def test_email_verified_only_after_password_reset(
    settings,
    confirm_by_get,
    db,
    client,
    mailoutbox,
    get_last_password_reset_code,
    user_factory,
    headless_reverse,
    password_factory,
):
    settings.ACCOUNT_EMAIL_VERIFICATION = "mandatory"
    settings.ACCOUNT_LOGIN_METHODS = {"email"}
    user = user_factory(email_verified=False)
    address = EmailAddress.objects.get(user=user, email=user.email, verified=False)
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": address.email,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    code = get_last_password_reset_code(client, mailoutbox)
    url = headless_reverse("headless:account:reset_password")
    if confirm_by_get:
        resp = client.get(url, HTTP_X_PASSWORD_RESET_KEY=code)
        assert resp.status_code == HTTPStatus.OK
        address.refresh_from_db()
        assert not address.verified

    password = password_factory()
    resp = client.post(
        url,
        {"key": code, "password": password},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    user.refresh_from_db()
    assert user.check_password(password)
    address.refresh_from_db()
    assert address.verified


def test_reset_aborted_when_recipient_removed(
    client,
    user_factory,
    password_factory,
    get_last_password_reset_code,
    headless_reverse,
    mailoutbox,
    settings,
):
    settings.ACCOUNT_EMAIL_VERIFICATION = "mandatory"
    settings.ACCOUNT_LOGIN_ON_PASSWORD_RESET = True
    user = user_factory(email_verified=False)
    old_password = user.password
    address = EmailAddress.objects.create(user=user, email="other@example.org")
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        {"email": address.email},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    code = get_last_password_reset_code(client, mailoutbox)
    url = headless_reverse("headless:account:reset_password")
    assert client.get(url, HTTP_X_PASSWORD_RESET_KEY=code).status_code == HTTPStatus.OK
    address.remove()
    resp = client.post(
        url,
        {"key": code, "password": password_factory()},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.CONFLICT
    user.refresh_from_db()
    assert user.password == old_password
    assert (
        client.get(url, HTTP_X_PASSWORD_RESET_KEY=code).status_code
        == HTTPStatus.CONFLICT
    )


def test_password_change_invalidates_reset_process(
    client,
    user,
    mailoutbox,
    password_factory,
    headless_reverse,
    get_last_password_reset_code,
):
    changed_password = password_factory()
    attacker_password = password_factory()

    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={"email": user.email},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED
    code = get_last_password_reset_code(client, mailoutbox)

    resp = client.get(
        headless_reverse("headless:account:reset_password"),
        HTTP_X_PASSWORD_RESET_KEY=code,
    )
    assert resp.status_code == HTTPStatus.OK

    user.set_password(changed_password)
    user.save()

    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={"key": code, "password": attacker_password},
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.CONFLICT
    user.refresh_from_db()
    assert user.check_password(changed_password)
    assert not user.check_password(attacker_password)
