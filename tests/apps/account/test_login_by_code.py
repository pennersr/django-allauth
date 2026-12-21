from http import HTTPStatus
from unittest.mock import ANY, patch

from django.urls import reverse

import pytest

from allauth import app_settings as allauth_settings
from allauth.account.authentication import get_authentication_records
from allauth.account.internal.stagekit import LOGIN_SESSION_KEY
from allauth.account.models import EmailAddress
from allauth.account.stages import LoginByCodeStage


@pytest.fixture
def get_expected_login_code():
    def f(client):
        return client.session[LOGIN_SESSION_KEY]["state"]["stages"][
            LoginByCodeStage.key
        ]["data"]["code"]

    return f


@pytest.fixture
def request_login_by_code(mailoutbox, get_expected_login_code):
    def f(client, email):
        resp = client.get(f"{reverse('account_request_login_code')}?next=/foo")
        assert resp.status_code == HTTPStatus.OK
        assert b'value="/foo"' in resp.content
        resp = client.post(
            reverse("account_request_login_code"), data={"email": email, "next": "/foo"}
        )
        assert resp.status_code == HTTPStatus.FOUND
        assert (
            resp["location"] == f"{reverse('account_confirm_login_code')}?next=%2Ffoo"
        )
        assert len(mailoutbox) == 1
        code = get_expected_login_code(client)
        assert len(code) == 9
        assert code in mailoutbox[0].body
        return code

    return f


@pytest.mark.parametrize("email_verified", [False, True])
def test_login_by_code(client, user, request_login_by_code, settings, email_verified):
    settings.ACCOUNT_EMAIL_VERIFICATION = "mandatory"
    code = request_login_by_code(client, user.email)
    code_with_ws = f" {code[0:3]} {code[3:]}"
    resp = client.post(
        reverse("account_confirm_login_code"),
        data={"code": code_with_ws, "next": "/foo"},
    )
    assert resp.status_code == HTTPStatus.FOUND
    assert LOGIN_SESSION_KEY not in client.session
    assert resp["location"] == "/foo"
    user.refresh_from_db()
    assert EmailAddress.objects.get(user=user).verified
    assert user.has_usable_password() is email_verified
    assert get_authentication_records(resp.wsgi_request, user)[-1] == {
        "method": "code",
        "email": user.email,
        "at": ANY,
    }


def test_login_by_code_secondary_email(
    client, user, user_password, request_login_by_code
):
    client.force_login(user)
    client.logout()
    address = EmailAddress.objects.create(user=user, email="secondary@example.org")
    code = request_login_by_code(client, address.email)
    client.post(reverse("account_confirm_login_code"), data={"code": code})
    address.refresh_from_db()
    user.refresh_from_db()
    assert address.verified
    assert user.check_password(user_password)


def test_login_by_code_resend_limited(
    client, user, request_login_by_code, settings, get_expected_login_code
):
    settings.ACCOUNT_LOGIN_BY_CODE_SUPPORTS_RESEND = 2
    code = request_login_by_code(client, user.email)
    for i in range(3):
        resp = client.post(
            reverse("account_confirm_login_code"), data={"action": "resend"}
        )

        assert resp.status_code == (
            # Form error if resend not possible
            HTTPStatus.OK
            if i == 2
            # If resend allowed, the resend form is valid and results in a redirect.
            else HTTPStatus.FOUND
        )
        new_code = get_expected_login_code(client)
        if i == 2:
            assert new_code == code
        else:
            assert new_code != code
            code = new_code


def test_login_by_code_resend_uses_new_code(
    client, user, request_login_by_code, settings, get_expected_login_code
):
    settings.ACCOUNT_LOGIN_BY_CODE_SUPPORTS_RESEND = 2
    code = request_login_by_code(client, user.email)
    resp = client.post(reverse("account_confirm_login_code"), data={"action": "resend"})
    assert resp.status_code == HTTPStatus.FOUND
    assert resp["location"] == reverse("account_confirm_login_code")
    new_code = get_expected_login_code(client)
    assert new_code != code
    resp = client.post(reverse("account_confirm_login_code"), data={"code": new_code})
    assert resp.status_code == HTTPStatus.FOUND
    assert resp["location"] == settings.LOGIN_REDIRECT_URL


def test_login_by_code_max_attempts(client, user, request_login_by_code, settings):
    settings.ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = 2
    request_login_by_code(client, user.email)
    for i in range(3):
        with patch(
            "allauth.account.signals.login_code_rejected"
        ) as code_rejected_signal:
            resp = client.post(
                reverse("account_confirm_login_code"), data={"code": "wrong"}
            )
            if i >= 1:
                assert resp.status_code == HTTPStatus.FOUND
                assert resp["location"] == reverse("account_request_login_code")
                assert LOGIN_SESSION_KEY not in client.session
            else:
                assert resp.status_code == HTTPStatus.OK
                assert LOGIN_SESSION_KEY in client.session
                assert resp.context["form"].errors == {"code": ["Incorrect code."]}

            signal_called = i <= 1
            assert code_rejected_signal.send.called == signal_called
            if signal_called:
                signal_kwargs = code_rejected_signal.send.call_args[1]
                assert signal_kwargs["user"] == user
                assert signal_kwargs["last_attempt"] == (i == 1)


def test_login_by_code_unknown_user(mailoutbox, client, db):
    resp = client.post(
        reverse("account_request_login_code"),
        data={"email": "unknown@email.org"},
    )
    assert resp.status_code == HTTPStatus.FOUND
    assert resp["location"] == reverse("account_confirm_login_code")
    resp = client.post(reverse("account_confirm_login_code"), data={"code": "123456"})


@pytest.mark.parametrize(
    "setting,code_required",
    [
        (True, True),
        ({"password"}, True),
        ({"socialaccount"}, False),
    ],
)
def test_login_by_code_required(
    client, settings, user_factory, password_factory, setting, code_required
):
    password = password_factory()
    user = user_factory(password=password, email_verified=False)
    email_address = EmailAddress.objects.get(email=user.email)
    assert not email_address.verified
    settings.ACCOUNT_LOGIN_BY_CODE_REQUIRED = setting
    resp = client.post(
        reverse("account_login"),
        data={"login": user.username, "password": password},
    )
    assert resp.status_code == HTTPStatus.FOUND
    if code_required:
        assert resp["location"] == reverse("account_confirm_login_code")
        code = client.session[LOGIN_SESSION_KEY]["state"]["stages"][
            LoginByCodeStage.key
        ]["data"]["code"]
        resp = client.get(
            reverse("account_confirm_login_code"),
            data={"login": user.username, "password": password},
        )
        assert resp.status_code == HTTPStatus.OK
        resp = client.post(reverse("account_confirm_login_code"), data={"code": code})
        email_address.refresh_from_db()
        assert email_address.verified
        user.refresh_from_db()
        assert user.check_password(password)
    assert resp["location"] == settings.LOGIN_REDIRECT_URL


def test_login_by_code_redirect(client, user, request_login_by_code):
    request_login_by_code(client, user.email)
    resp = client.get(reverse("account_login"))
    assert resp["location"] == reverse("account_confirm_login_code")


@pytest.mark.parametrize("action", ["", "trust"])
def test_trust_flow(
    client,
    user,
    user_password,
    settings_impacting_urls,
    action,
    settings,
):
    if not allauth_settings.MFA_ENABLED:
        return

    with settings_impacting_urls(
        ACCOUNT_LOGIN_BY_CODE_TRUST_ENABLED=True, ACCOUNT_LOGIN_BY_CODE_REQUIRED=True
    ):
        # Login
        resp = client.post(
            reverse("account_login"),
            {"login": user.username, "password": user_password},
        )
        assert resp.status_code == HTTPStatus.FOUND
        assert resp["location"] == reverse("account_confirm_login_code")

        code = client.session[LOGIN_SESSION_KEY]["state"]["stages"][
            LoginByCodeStage.key
        ]["data"]["code"]

        # Enter code
        resp = client.post(reverse("account_confirm_login_code"), data={"code": code})
        assert resp.status_code == HTTPStatus.FOUND
        assert resp["location"] == reverse("mfa_trust")

        # Indicate trust
        resp = client.post(
            reverse("mfa_trust"),
            {"action": action},
        )
        assert resp["location"] == settings.LOGIN_REDIRECT_URL

        # Sign out
        resp = client.post(
            reverse("account_logout"),
        )
        assert resp.status_code == HTTPStatus.FOUND

        # Sign in
        resp = client.post(
            reverse("account_login"),
            {"login": user.username, "password": user_password},
        )
        assert resp.status_code == HTTPStatus.FOUND
        assert resp["location"] == (
            settings.LOGIN_REDIRECT_URL
            if action == "trust"
            else reverse("account_confirm_login_code")
        )


def test_trust_while_already_register(
    client, user, user_password, settings_impacting_urls, settings, mailoutbox
):
    if not allauth_settings.MFA_ENABLED:
        return

    with settings_impacting_urls(
        ACCOUNT_SIGNUP_FIELDS=["email*", "password*"],
        ACCOUNT_LOGIN_BY_CODE_TRUST_ENABLED=True,
        ACCOUNT_LOGIN_BY_CODE_REQUIRED=True,
        ACCOUNT_PREVENT_ENUMERATION=True,
        ACCOUNT_EMAIL_VERIFICATION="mandatory",
    ):
        resp = client.post(
            reverse("account_signup"),
            {"email": user.email, "password": user_password},
        )
        assert resp.status_code == HTTPStatus.FOUND
        assert resp["location"] == reverse("account_confirm_login_code")
        assert mailoutbox[0].subject == "[example.com] Account Already Exists"
