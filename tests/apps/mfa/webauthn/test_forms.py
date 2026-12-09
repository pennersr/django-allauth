import pytest

from allauth.mfa.webauthn.forms import AddWebAuthnForm


@pytest.mark.parametrize("credential", ["0", "false"])
def test_add_webauthn_form_rejects_non_object_credential(user, credential):
    form = AddWebAuthnForm(user=user, data={"credential": credential})

    assert not form.is_valid()
