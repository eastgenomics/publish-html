# tests/test_models.py
import dataclasses

import pytest

from publish_html import __version__
from publish_html.errors import (
    ConfigError,
    CredentialError,
    IdentityMismatch,
    InputError,
    OverwriteRefused,
    PublishError,
    UploadError,
)
from publish_html.models import Credentials, PublishResult


def test_version():
    assert __version__ == "0.1.0"


@pytest.mark.parametrize("cls", [ConfigError, InputError, CredentialError, UploadError])
def test_errors_are_publish_errors(cls):
    assert issubclass(cls, PublishError)


def test_specific_errors():
    assert issubclass(IdentityMismatch, CredentialError)
    assert issubclass(OverwriteRefused, UploadError)


def test_credentials_never_print_their_values():
    creds = Credentials("ASIAEXAMPLE", "s3cr3t", "t0ken")
    for text in (repr(creds), str(creds), f"{creds}"):
        assert "s3cr3t" not in text and "t0ken" not in text and "ASIAEXAMPLE" not in text


def test_models_are_frozen():
    result = PublishResult("u", "b", "k", 1, "0" * 64)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.url = "x"
