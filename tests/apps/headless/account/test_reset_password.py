from http import HTTPStatus

from django.urls import reverse

import pytest

from allauth import app_settings as allauth_settings


@pytest.mark.skipif(
    not allauth_settings.SOCIALACCOUNT_ENABLED, reason="No socialaccount"
)
@pytest.mark.parametrize(
    "by_code,login_on_reset", [(False, False), (True, False), (True, True)]
)
def test_password_reset_disconnects_unverified_signup_social_account(
    client,
    user_factory,
    mailoutbox,
    password_factory,
    settings_impacting_urls,
    headless_reverse,
    get_last_password_reset_code,
    by_code,
    login_on_reset,
):
    from allauth.socialaccount.models import SocialAccount

    user = user_factory(email_verified=False, password="!")
    account = SocialAccount.objects.create(
        user=user, provider="unittest-server", uid="123"
    )
    with settings_impacting_urls(
        ACCOUNT_EMAIL_VERIFICATION="mandatory",
        ACCOUNT_PASSWORD_RESET_BY_CODE_ENABLED=by_code,
        ACCOUNT_LOGIN_ON_PASSWORD_RESET=login_on_reset,
    ):
        resp = client.post(
            headless_reverse("headless:account:request_password_reset"),
            {"email": user.email},
            content_type="application/json",
        )
        assert resp.status_code == (
            HTTPStatus.UNAUTHORIZED if by_code else HTTPStatus.OK
        )
        url = headless_reverse("headless:account:reset_password")
        if by_code:
            key = get_last_password_reset_code(client, mailoutbox)
            resp = client.get(url, HTTP_X_PASSWORD_RESET_KEY=key)
            assert resp.status_code == HTTPStatus.OK
        else:
            link = next(
                line for line in mailoutbox[-1].body.splitlines() if "/key/" in line
            )
            key = link.split("/")[-2]

        resp = client.post(
            url, {"key": key, "password": "a"}, content_type="application/json"
        )
        assert resp.status_code == HTTPStatus.BAD_REQUEST
        assert SocialAccount.objects.filter(pk=account.pk).exists()

        password = password_factory()
        resp = client.post(
            url, {"key": key, "password": password}, content_type="application/json"
        )
        assert resp.status_code == (
            HTTPStatus.OK if login_on_reset else HTTPStatus.UNAUTHORIZED
        )
        assert not SocialAccount.objects.filter(pk=account.pk).exists()
        user.refresh_from_db()
        assert user.check_password(password)


def test_password_reset_flow(
    client, user, mailoutbox, password_factory, settings, headless_reverse
):
    settings.ACCOUNT_EMAIL_NOTIFICATIONS = True

    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": user.email,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.OK
    assert len(mailoutbox) == 1
    body = mailoutbox[0].body
    # Extract URL for `password_reset_from_key` view
    url = body[body.find("/password/reset/") :].split()[0]
    key = url.split("/")[-2]
    password = password_factory()

    # Too simple password
    resp = client.post(
        headless_reverse("headless:account:reset_password"),
        data={
            "key": key,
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
            "key": key,
            "password": password,
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.UNAUTHORIZED

    user.refresh_from_db()
    assert user.check_password(password)
    assert len(mailoutbox) == 2  # The security notification


@pytest.mark.parametrize("method", ["get", "post"])
def test_password_reset_flow_wrong_key(
    client, password_factory, headless_reverse, method
):
    password = password_factory()

    if method == "get":
        resp = client.get(
            headless_reverse("headless:account:reset_password"),
            HTTP_X_PASSWORD_RESET_KEY="wrong",
        )
    else:
        resp = client.post(
            headless_reverse("headless:account:reset_password"),
            data={
                "key": "wrong",
                "password": password,
            },
            content_type="application/json",
        )
    assert resp.status_code == HTTPStatus.BAD_REQUEST
    assert resp.json() == {
        "status": HTTPStatus.BAD_REQUEST,
        "errors": [
            {
                "param": "key",
                "code": "invalid_password_reset",
                "message": "The password reset token was invalid.",
            }
        ],
    }


def test_password_reset_flow_unknown_user(
    client, db, mailoutbox, password_factory, settings, headless_reverse
):
    resp = client.post(
        headless_reverse("headless:account:request_password_reset"),
        data={
            "email": "not@registered.org",
        },
        content_type="application/json",
    )
    assert resp.status_code == HTTPStatus.OK
    assert len(mailoutbox) == 1
    body = mailoutbox[0].body
    if getattr(settings, "HEADLESS_ONLY", False):
        assert settings.HEADLESS_FRONTEND_URLS["account_signup"] in body
    else:
        assert reverse("account_signup") in body


def test_reset_password_rate_limit(
    auth_client, user, headless_reverse, settings, enable_cache
):
    settings.ACCOUNT_RATE_LIMITS = {"reset_password": "1/m/ip"}
    for attempt in range(2):
        resp = auth_client.post(
            headless_reverse("headless:account:request_password_reset"),
            data={"email": user.email},
            content_type="application/json",
        )
        expected_status = (
            HTTPStatus.OK if attempt == 0 else HTTPStatus.TOO_MANY_REQUESTS
        )
        assert resp.status_code == expected_status
        assert resp.json()["status"] == expected_status


def test_password_reset_key_rate_limit(
    client,
    user,
    settings,
    headless_reverse,
    password_reset_key_generator,
    enable_cache,
):
    settings.ACCOUNT_RATE_LIMITS = {"reset_password_from_key": "1/m/ip"}
    for attempt in range(2):
        resp = client.post(
            headless_reverse("headless:account:reset_password"),
            data={
                "key": password_reset_key_generator(user),
                "password": "a",  # too short
            },
            content_type="application/json",
        )
        expected_status = (
            HTTPStatus.TOO_MANY_REQUESTS if attempt else HTTPStatus.BAD_REQUEST
        )
        assert resp.status_code == expected_status
        assert resp.json()["status"] == expected_status
