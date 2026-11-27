from django.apps import apps
from django.urls import include, path


urlpatterns = [
    path("headless/", include("tests.projects.common.headless.urls")),
    path("account/", include("tests.projects.common.account.urls")),
]

if apps.is_installed("allauth.idp.oidc"):
    urlpatterns.append(path("idp/", include("tests.projects.common.idp.urls")))
