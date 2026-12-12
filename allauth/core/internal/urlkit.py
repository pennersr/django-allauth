from django.conf import settings
from django.http import Http404
from django.urls import ResolverMatch, resolve

from allauth import app_settings


def raise_404_when_headless_only() -> None:
    if app_settings.HEADLESS_ONLY:
        raise Http404


def script_aware_resolve(path: str) -> ResolverMatch:
    """
    Django's reverse/resolve is asymmetric. reverse() adds `FORCE_SCRIPT_NAME`,
    yet, resolve() won't handle it.
    """
    if settings.FORCE_SCRIPT_NAME and path.startswith(settings.FORCE_SCRIPT_NAME):
        path = path.removeprefix(settings.FORCE_SCRIPT_NAME)
    return resolve(path)
