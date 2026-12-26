from __future__ import annotations

import abc
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser

from allauth.account.internal.userkit import (
    get_user_auth_hash,
    matches_user_auth_hash,
    str_to_user_id,
    user_id_to_str,
)
from allauth.core.exceptions import ImmediateHttpResponse, RateLimited


class AbstractCodeVerificationProcess(abc.ABC):
    def __init__(
        self,
        max_attempts: int,
        timeout: int,
        state: dict,
        user: AbstractBaseUser | None = None,
    ) -> None:
        self._user = user
        self.max_attempts = max_attempts
        self.timeout = timeout
        self.state = state

    @property
    def user(self) -> AbstractBaseUser | None:
        if self._user:
            return self._user
        user_id = self.state.get("user_id")
        if user_id is None:
            return None
        user_id = str_to_user_id(user_id)
        self._user = get_user_model().objects.filter(pk=user_id).first()
        return self._user

    @property
    def code(self) -> str:
        return self.state.get("code", "")

    @classmethod
    def initial_state(
        cls,
        user: AbstractBaseUser | None,
        email: str | None = None,
        phone: str | None = None,
    ) -> dict[str, Any]:
        state: dict[str, Any] = {
            "at": time.time(),
            "failed_attempts": 0,
            "resend_count": 0,
            "change_count": 0,
        }
        if email:
            state["email"] = email
        if phone:
            state["phone"] = phone
        if user:
            state["user_id"] = user_id_to_str(user)
            auth_hash = get_user_auth_hash(user)
            if auth_hash is not None:
                state["user_auth_hash"] = auth_hash
        return state

    def record_invalid_attempt(self) -> bool:
        self.state["failed_attempts"] += 1
        if self.state["failed_attempts"] >= self.max_attempts:
            self.abort()
            return False
        self.persist()
        return True

    def abort_if_invalid(self):
        if not self.is_valid():
            self.abort()
            return None
        return self

    def is_valid(self) -> bool:
        if self.state.get("user_id") is not None:
            user = self.user
            if not user:
                # The user the code was sent for has been deleted since.
                return False
            user_auth_hash = self.state.get("user_auth_hash")
            if user_auth_hash is not None and not matches_user_auth_hash(
                user, user_auth_hash
            ):
                return False
        return time.time() - self.state["at"] <= self.timeout

    @contextmanager
    def state_transaction(self) -> Iterator[None]:
        prev_state = self.state.copy()
        try:
            yield
        except (ImmediateHttpResponse, RateLimited):
            self.state.clear()
            self.state.update(prev_state)
            raise

    @abc.abstractmethod
    def persist(self) -> None: ...  # noqa: E704

    @abc.abstractmethod
    def send(self) -> None: ...  # noqa: E704

    @abc.abstractmethod
    def abort(self) -> None: ...  # noqa: E704

    def is_resend_quota_reached(self, quota: int) -> bool:
        return self.state["resend_count"] >= quota

    def is_change_quota_reached(self, quota: int) -> bool:
        return self.state["change_count"] >= quota

    def record_change(
        self, *, email: str | None = None, phone: str | None = None
    ) -> None:
        self.state["change_count"] += 1
        if email:
            self.state["email"] = email
        if phone:
            self.state["phone"] = phone

    def record_resend(self) -> None:
        self.state["resend_count"] += 1

    @property
    def can_resend(self) -> bool:
        return False

    @property
    def can_change(self) -> bool:
        return False
