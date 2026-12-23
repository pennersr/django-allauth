from __future__ import annotations

import time
from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser
from django.core import exceptions, validators
from django.db import transaction
from django.http import HttpRequest, HttpResponse

from allauth import app_settings as allauth_settings
from allauth.account import app_settings
from allauth.account.adapter import get_adapter
from allauth.account.app_settings import LoginMethod
from allauth.account.internal.userkit import did_user_login, user_id_to_str
from allauth.account.models import Login
from allauth.account.signals import authentication_step_completed
from allauth.core.exceptions import ImmediateHttpResponse


AUTHENTICATION_METHODS_SESSION_KEY = "account_authentication_methods"
_AUTHENTICATION_METHODS_USER_SESSION_KEY = "account_authentication_methods_user"


def get_authentication_records(
    request: HttpRequest, user: AbstractBaseUser | None = None
) -> list[dict]:
    if user is None or user.pk is None:
        return []
    stored_user_id = request.session.get(_AUTHENTICATION_METHODS_USER_SESSION_KEY)
    user_id = user_id_to_str(user)
    if user_id != stored_user_id:
        return []
    records = request.session.get(AUTHENTICATION_METHODS_SESSION_KEY)
    if not isinstance(records, list):
        return []
    return records


def record_authentication(
    request: HttpRequest,
    user: AbstractBaseUser | None,
    method: str,
    **extra_data,
) -> None:
    """Here we keep a log of all authentication methods used within the current
    session.  Important to note is that having entries here does not imply that
    a user is fully signed in. For example, consider a case where a user
    authenticates using a password, but fails to complete the 2FA challenge. In
    that case, ``request.user`` is still anonymous, yet, we do have an entry
    here.

    Example data::

        {'method': 'password',
         'at': 1701423602.7184925,
         'username': 'john.doe'}

        {'method': 'socialaccount',
         'at': 1701423567.6368647,
         'provider': 'amazon',
         'uid': 'amzn1.account.K2LI23KL2LK2'}

        {'method': 'mfa',
         'at': 1701423602.6392953,
         'id': 1,
         'type': 'totp'}

    """
    if user is None or not user.is_authenticated or user.pk is None:
        return
    data = {
        "method": method,
        "at": time.time(),
    }
    for k, v in extra_data.items():
        if v is not None:
            data[k] = v
    records = [*get_authentication_records(request, user)]
    records.append(data)
    request.session[AUTHENTICATION_METHODS_SESSION_KEY] = records
    request.session[_AUTHENTICATION_METHODS_USER_SESSION_KEY] = user_id_to_str(user)
    authentication_step_completed.send(
        sender=user.__class__, request=request, method=method, user=user, **extra_data
    )


def clear_authentication_records(request: HttpRequest) -> None:
    request.session.pop(AUTHENTICATION_METHODS_SESSION_KEY, None)
    request.session.pop(_AUTHENTICATION_METHODS_USER_SESSION_KEY, None)


def _get_login_hook_kwargs(login: Login) -> dict[str, Any]:
    """
    TODO: Just break backwards compatibility and pass only `login` to
    `pre/post_login()`.
    """
    return dict(
        email_verification=login.email_verification,
        redirect_url=login.redirect_url,
        signal_kwargs=login.signal_kwargs,
        signup=login.signup,
        email=login.email,
    )


def should_wipe_credentials(
    user: AbstractBaseUser,
    *,
    email: str | None = None,
    phone: str | None = None,
    first_login_only: bool = False,
) -> bool:
    from allauth.account.utils import has_verified_email

    # Without auto-connect, every social login can match the same unverified
    # address. Preserve existing sessions once there is no password to wipe.
    if did_user_login(user) and (first_login_only or not user.has_usable_password()):
        return False
    if email:
        return not has_verified_email(user, email)
    if phone:
        return get_adapter().get_phone(user) == (phone, False)
    raise ValueError("Expected an email address or phone number")


def wipe_credentials_if_unverified(
    request: HttpRequest,
    user: AbstractBaseUser,
    *,
    email: str | None = None,
    phone: str | None = None,
) -> None:
    if should_wipe_credentials(user, email=email, phone=phone):
        wipe_credentials(request, user, email=email, phone=phone)


def wipe_credentials(
    request: HttpRequest,
    user: AbstractBaseUser,
    *,
    email: str | None = None,
    phone: str | None = None,
    password_reset: bool = False,
) -> None:
    """
    Consider a scenario where an attacker signs up for an account using the
    email address of a victim. Obviously, the email address cannot be
    verified, yet the attacker -- knowing the password -- can wait until the
    victim appears.  When the victim signs in using email authentication, it
    is not obvious that the victim is signing into an account that was not
    created by the victim. As a result, both the attacker and the victim now
    have access to the account. To prevent this, we wipe the password of the
    account in case the email address was not verified. If verification
    is mandatory and the user has never logged in, we also disconnect any
    social accounts. For login by code using an unverified email address or
    phone number, we only perform this cleanup on first login.
    """
    # A reset link identifies the user but not the recipient.
    if email or password_reset:
        mandatory = (
            app_settings.EMAIL_VERIFICATION
            == app_settings.EmailVerificationMethod.MANDATORY
        )
    elif phone:
        mandatory = (
            "phone" in app_settings.SIGNUP_FIELDS
            and app_settings.PHONE_VERIFICATION_ENABLED
        )
    else:
        raise ValueError("Expected an email address or phone number")

    with transaction.atomic():
        # A password reset has already replaced the old password.
        if not password_reset:
            # Rotate even an unusable password to invalidate existing sessions.
            user.set_unusable_password()
            user.save(update_fields=["password"])
        # Without mandatory verification, users may have legitimately connected
        # social accounts before verifying their email address or phone number.
        # An established account may also have an unverified secondary address.
        if (
            allauth_settings.SOCIALACCOUNT_ENABLED
            and mandatory
            and not did_user_login(user)
        ):
            from allauth.socialaccount.models import SocialAccount

            SocialAccount.objects.filter(user_id=user.pk).delete()

    # Also wipe any other sessions (upstream integrators may hook up to the
    # ending of the sessions to trigger e.g. backchannel logout).
    if allauth_settings.USERSESSIONS_ENABLED:
        from allauth.usersessions.internal.flows.sessions import end_other_sessions

        end_other_sessions(request, user)


def perform_password_login(
    request: HttpRequest, credentials: dict[str, Any], login: Login
) -> HttpResponse:
    extra_data = {
        field: credentials.get(field)
        for field in ["email", "username"]
        if credentials.get(field)
    }
    record_authentication(request, login.user, method="password", **extra_data)
    return perform_login(request, login)


def perform_login(request: HttpRequest, login: Login) -> HttpResponse:
    adapter = get_adapter()
    hook_kwargs = _get_login_hook_kwargs(login)
    if login.user:
        response = adapter.pre_login(request, login.user, **hook_kwargs)
        if response:
            return response
    return resume_login(request, login)


def resume_login(request: HttpRequest, login: Login) -> HttpResponse:
    from allauth.account.stages import LoginStageController

    adapter = get_adapter()
    ctrl = LoginStageController(request, login)
    response: HttpResponse
    try:
        response = ctrl.handle()
        if response:
            return response
        user = login.user
        assert user  # nosec
        adapter.login(request, user)
        hook_kwargs = _get_login_hook_kwargs(login)
        response = adapter.post_login(request, user, **hook_kwargs)
        if response:
            return response
    except ImmediateHttpResponse as e:
        if allauth_settings.HEADLESS_ENABLED:
            from allauth.headless.internal.restkit.response import APIResponse

            if isinstance(e.response, APIResponse):
                raise e
        response = e.response
    return response


def is_login_rate_limited(request: HttpRequest, login: Login) -> bool:
    from allauth.account.internal.flows.email_verification import (
        is_verification_rate_limited,
    )

    if is_verification_rate_limited(request, login):
        return True
    return False


def derive_login_method(login: str) -> LoginMethod:
    if len(app_settings.LOGIN_METHODS) == 1:
        return next(iter(app_settings.LOGIN_METHODS))
    if LoginMethod.EMAIL in app_settings.LOGIN_METHODS:
        try:
            validators.validate_email(login)
            return LoginMethod.EMAIL
        except exceptions.ValidationError:
            pass
    if LoginMethod.PHONE in app_settings.LOGIN_METHODS:
        try:
            get_adapter().phone_form_field(required=True).clean(login)
            return LoginMethod.PHONE
        except exceptions.ValidationError:
            pass
    return LoginMethod.USERNAME
