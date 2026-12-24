from __future__ import annotations

from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.sessions.backends.base import SessionBase
from django.db import transaction
from django.http import HttpRequest

from allauth.core import context
from allauth.core.internal.httpkit import (
    authenticated_user,
    get_authorization_credential,
)
from allauth.headless import app_settings
from allauth.headless.internal import sessionkit
from allauth.headless.tokens.strategies.base import AbstractTokenStrategy
from allauth.headless.tokens.strategies.jwt import internal
from allauth.usersessions.internal import usersessionkit


class JWTTokenStrategy(AbstractTokenStrategy):
    @classmethod
    def openapi_spec(cls) -> dict[str, Any]:
        scheme = app_settings.JWT_AUTHORIZATION_HEADER_SCHEME
        spec = super().openapi_spec()
        description = (
            f"JWT access token, using the `{scheme}` authorization scheme. "
            "Only needed when `client` is equal to `app`."
        )
        jwt_security_scheme = {
            "type": "http",
            "scheme": scheme.lower(),
            "description": description,
        }
        if scheme.lower() == "bearer":
            jwt_security_scheme["bearerFormat"] = "JWT"
        spec["securitySchemes"]["JWT"] = jwt_security_scheme
        spec["security"].insert(-1, {"JWT": []})
        return spec

    def get_session_token(self, request: HttpRequest) -> str | None:
        ret = super().get_session_token(request)
        if ret:
            return ret
        payload = self._get_access_token(request)
        if not payload:
            return None
        return internal.session_key_from_sid(payload["sid"])

    def _get_access_token(self, request: HttpRequest):
        access_token = get_authorization_credential(
            request, app_settings.JWT_AUTHORIZATION_HEADER_SCHEME
        )
        if access_token is None:
            return None
        result = internal.validate_access_token(access_token)
        if result is None:
            return None
        return result.payload

    def create_session_token(self, request: HttpRequest) -> str:
        if not request.session.session_key:
            request.session.save()
        key = request.session.session_key
        # We did save
        assert isinstance(key, str)  # nosec
        return key

    def create_access_token_payload(
        self, request: HttpRequest
    ) -> dict[str, Any] | None:
        ret = super().create_access_token_payload(request)
        if ret is not None:
            user = authenticated_user(request)
            ret["refresh_token"] = internal.create_refresh_token(user, request.session)
        return ret

    def lookup_session(self, session_token: str) -> SessionBase | None:
        return sessionkit.lookup_session(session_token)

    def create_access_token(self, request: HttpRequest) -> str | None:
        user = authenticated_user(request)
        claims = self.get_claims(user)
        return internal.create_access_token(user, request.session, claims)

    def get_claims(self, user: AbstractBaseUser) -> dict[str, Any]:
        """
        Returns additional claims to be included in the access token.  Note that
        the following claims are reserved and will be automatically set by allauth regardless of what you return:
         - ``iat``
         - ``exp``
         - ``sid``
         - ``jti``
         - ``token_use``
         - ``sub``
        """
        return {}

    @transaction.atomic
    def refresh_token(self, refresh_token: str) -> tuple[str, str] | None:
        user_session_payload = internal.validate_refresh_token(refresh_token)
        if user_session_payload is None:
            return None
        user, session, payload = user_session_payload
        access_token = internal.create_access_token(
            user, session, self.get_claims(user)
        )
        if app_settings.JWT_ROTATE_REFRESH_TOKEN:
            internal.invalidate_refresh_token(session, payload)
            next_refresh_token = internal.create_refresh_token(user, session)
        else:
            next_refresh_token = refresh_token
        session.save()
        usersessionkit.track_activity(context.request, user=user, session=session)
        return access_token, next_refresh_token
