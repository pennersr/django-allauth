import requests
from http import HTTPStatus

from django.test import TestCase

from allauth.socialaccount.models import SocialToken
from allauth.socialaccount.providers.spotify.provider import SpotifyOAuth2Provider
from allauth.socialaccount.providers.spotify.views import SpotifyOAuth2Adapter
from tests.apps.socialaccount.base import OAuth2TestsMixin
from tests.mocking import MockedResponse


class SpotifyOAuth2Tests(OAuth2TestsMixin, TestCase):
    provider_id = SpotifyOAuth2Provider.id

    def get_mocked_response(self):
        return MockedResponse(
            HTTPStatus.OK,
            """{
          "birthdate": "1937-06-01",
          "country": "SE",
          "display_name": "JM Wizzler",
          "email": "email@example.com",
          "external_urls": {
            "spotify": "https://open.spotify.com/user/wizzler"
          },
          "followers" : {
            "href" : null,
            "total" : 3829
          },
          "href": "https://api.spotify.com/v1/users/wizzler",
          "id": "wizzler",
          "images": [
            {
              "height": null,
              "url":
              "https://fbcdn-profile-a.akamaihd.net/hprofile-ak-frc3/t1.0-1/1970403_10152215092574354_1798272330_n.jpg",
              "width": null
            }
          ],
          "product": "premium",
          "type": "user",
          "uri": "spotify:user:wizzler"
        }""",
        )  # noqa

    def get_expected_to_str(self):
        return "email@example.com"

    def test_profile_request(self):
        adapter = SpotifyOAuth2Adapter(self.request)
        token = SocialToken(token=self.get_access_token())
        with self.mocked_response(self.get_mocked_response()):
            login = adapter.complete_login(self.request, self.app, token)
            args, kwargs = requests.Session.get.call_args
        self.assertEqual(login.account.uid, "wizzler")
        self.assertEqual(args[0], adapter.profile_url)
        self.assertNotIn("access_token", kwargs.get("params", {}))
        self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {token.token}")

    def test_profile_unauthorized(self):
        profile = requests.Response()
        profile.status_code = HTTPStatus.UNAUTHORIZED
        profile._content = (
            b'{"error":{"message":"Missing/invalid/expired access token","status":401}}'
        )
        resp = self.login(profile)
        self.assertTemplateUsed(resp, "socialaccount/authentication_error.html")
