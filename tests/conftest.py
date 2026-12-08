# tests/conftest.py
import os

import botocore.credentials
import botocore.httpsession
import botocore.tokens
import pytest


class NetworkBlocked(BaseException):
    """A request reached botocore's HTTP layer: every AWS call in these tests must be stubbed.

    A BaseException, so the package's own `except Exception` handlers (which turn AWS failures
    into PublishErrors) can't absorb it: a test with a missing stub fails instead of passing."""


@pytest.fixture(autouse=True)
def no_ambient_aws(monkeypatch, tmp_path):
    """Tests must not depend on (or leak into) the developer's AWS environment."""
    for var in [v for v in os.environ if v.startswith("AWS_")]:
        monkeypatch.delenv(var)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-aws-credentials"))
    monkeypatch.setenv("HOME", str(tmp_path))
    # botocore fixes its SSO token cache path when it is imported, before HOME changes above.
    sso_cache = tmp_path / "sso-cache"
    monkeypatch.setattr(botocore.credentials.SSOProvider, "_SSO_TOKEN_CACHE_DIR", str(sso_cache))
    monkeypatch.setattr(botocore.tokens.SSOTokenProvider, "_SSO_TOKEN_CACHE_DIR", str(sso_cache))
    # boto3's default session caches the config it parsed first; start each test without it.
    monkeypatch.setattr("boto3.DEFAULT_SESSION", None)

    def blocked(self, request):
        raise NetworkBlocked(f"unexpected network request to {request.url.split('?')[0]}")

    monkeypatch.setattr(botocore.httpsession.URLLib3Session, "send", blocked)


@pytest.fixture
def sso_cache_dir(tmp_path):
    """Where botocore reads and writes cached SSO tokens in a test (set by no_ambient_aws)."""
    return tmp_path / "sso-cache"


@pytest.fixture
def html(tmp_path):
    path = tmp_path / "145338905-26246S0070.igv.bars.html"
    path.write_text("<!doctype html><html><body>viewer</body></html>")
    return path
