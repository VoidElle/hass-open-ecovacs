"""Tests of the library members login2 reaches. Nothing contacts Ecovacs."""

from deebot_client import authentication
import pytest

from custom_components.ecovacs.login2 import missing_login2_members


def test_library_has_everything() -> None:
    """The pinned deebot-client has every member the patch needs."""
    assert missing_login2_members() == ()


def test_missing_key_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """A renamed client key shows up in the guard."""
    monkeypatch.delattr(authentication, "_CLIENT_SECRET")
    assert missing_login2_members() == ("_CLIENT_SECRET",)
