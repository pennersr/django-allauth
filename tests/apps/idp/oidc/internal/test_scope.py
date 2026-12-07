import pytest

from allauth.idp.oidc.internal.scope import is_scope_granted


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        (None, False),
        ("POST", False),
        ("HEAD", False),
        ("GET", True),
    ],
)
def test_is_scope_granted_with_method_mapping(method, expected):
    assert is_scope_granted({"GET": []}, None, method) is expected
