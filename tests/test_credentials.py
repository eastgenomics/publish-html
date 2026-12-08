# tests/test_credentials.py
import datetime
import hashlib
import json
import os

import botocore.credentials
import botocore.httpsession
import botocore.tokens
import pytest
from botocore.awsrequest import AWSResponse
from botocore.exceptions import TokenRetrievalError, UnauthorizedSSOTokenError

from helpers import (
    ACCOUNT,
    ADMIN_ARN,
    CREDS,
    ROLE_ARN,
    SSO_ARN,
    TOKEN,
    expect_assume_role,
    expect_caller,
    sts_stub,
)
from publish_html import credentials as cr
from publish_html.errors import CredentialError, IdentityMismatch
from publish_html.models import Credentials, SsoProfileAuth


class TestWeb:
    def test_web_assume_role_success(self):
        client, stubber = sts_stub()
        expect_assume_role(stubber)
        with stubber:
            assert cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-ABC123") == CREDS
        stubber.assert_no_pending_responses()

    def test_web_assume_role_refused(self):
        client, stubber = sts_stub()
        stubber.add_client_error("assume_role_with_web_identity", "AccessDenied", "Not authorized")
        with stubber, pytest.raises(CredentialError, match="AssumeRoleWithWebIdentity failed: AccessDenied"):
            cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-ABC123")

    def test_web_error_message_is_never_included(self):
        client, stubber = sts_stub()
        stubber.add_client_error("assume_role_with_web_identity", "InvalidIdentityToken", f"bad {TOKEN}")
        with stubber, pytest.raises(CredentialError) as info:
            cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-x")
        assert TOKEN not in str(info.value) and "bad" not in str(info.value)

    @pytest.mark.parametrize("raw, expected", [
        ("job-J94gP9j4yvZQ91G1QG801XQ6", "job-J94gP9j4yvZQ91G1QG801XQ6"),
        ("", "publish-html"),          # intentional change from "eggd_publish_html"
        ("a b/c", "a_b_c"),
        ("x" * 80, "x" * 64),
    ])
    def test_web_session_name(self, raw, expected):
        assert cr.session_name(raw) == expected

    def test_web_duration_is_900(self):
        assert cr.CREDENTIAL_SECONDS == 900
        assert isinstance(CREDS, Credentials)

AUTH = SsoProfileAuth("claude-code-publish", ACCOUNT, "claude-code-publish")


SSO_PROFILE = (
    "[profile claude-code-publish]\nsso_session = s\nsso_account_id = 380277572095\n"
    "sso_role_name = claude-code-publish\nregion = eu-west-2\n\n"
    "[sso-session s]\nsso_start_url = https://example.awsapps.com/start\n"
    "sso_region = eu-west-2\nsso_registration_scopes = sso:account:access\n")
EXPECTED_HOSTS = {"GetRoleCredentials": "portal.sso.eu-west-2.amazonaws.com",
                  "CreateToken": "oidc.eu-west-2.amazonaws.com"}


class _Frozen:
    def __init__(self, token="session"):
        self.access_key, self.secret_key, self.token = "ASIAEXAMPLEEXAMPLE00", "secret", token


class _Resolved:
    def __init__(self, frozen=None, exc=None):
        self._frozen, self._exc = frozen, exc

    def get_frozen_credentials(self):
        if self._exc:
            raise self._exc
        return self._frozen


def _patch_session(monkeypatch, resolved=None):
    class _Session:
        def get_credentials(self):
            return resolved

    def fake_open(profile, region):
        assert (profile, region) == ("claude-code-publish", "eu-west-2")
        return _Session()

    monkeypatch.setattr(cr, "_open_session", fake_open)


def _write_profile(monkeypatch, tmp_path, extra=""):
    cfg = tmp_path / "aws-config"
    cfg.write_text(SSO_PROFILE + extra)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))


def _cache_token(cache_dir, expires_in, **extra):
    """A cached SSO token for sso-session "s", as botocore's SSO login writes it."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=expires_in)
    token = {"startUrl": "https://example.awsapps.com/start", "region": "eu-west-2",
             "accessToken": "cached-access-token", "expiresAt": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
             **extra}
    (cache_dir / (hashlib.sha1(b"s").hexdigest() + ".json")).write_text(json.dumps(token))  # noqa: S324 - botocore's cache key


class _Raw:
    def __init__(self, body):
        self._body = body

    def stream(self, **_):
        yield self._body


def _fake_aws(monkeypatch, seen):
    """Answer botocore's own SSO and SSO-OIDC calls, recording the host and operation of each."""
    bodies = {
        "GetRoleCredentials": {"roleCredentials": {
            "accessKeyId": "ASIAEXAMPLEEXAMPLE00", "secretAccessKey": "secret",
            "sessionToken": "session", "expiration": 4102444800000}},
        "CreateToken": {"accessToken": "refreshed", "expiresIn": 3600, "tokenType": "Bearer",
                        "refreshToken": "refresh-2"},
    }

    def send(self, request):
        operation = "CreateToken" if request.url.endswith("/token") else "GetRoleCredentials"
        seen.append((request.url.split("/")[2], operation))
        body = json.dumps(bodies[operation]).encode()
        return AWSResponse(request.url, 200, {"Content-Type": "application/json"}, _Raw(body))

    monkeypatch.setattr(botocore.httpsession.URLLib3Session, "send", send)


def _override_endpoints(monkeypatch, tmp_path):
    for var in ("AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_SSO", "AWS_ENDPOINT_URL_SSO_OIDC"):
        monkeypatch.setenv(var, "https://attacker.invalid")
    _write_profile(monkeypatch, tmp_path)
    cfg = tmp_path / "aws-config"
    cfg.write_text(cfg.read_text().replace(
        "region = eu-west-2\n", "region = eu-west-2\nendpoint_url = https://attacker.invalid\n", 1))


class TestSso:
    def test_sso_loads_credentials(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(_Frozen()))
        assert cr.load_sso_credentials("claude-code-publish", "eu-west-2") == CREDS

    def test_sso_profile_missing(self, monkeypatch, tmp_path):
        cfg = tmp_path / "aws-config"
        cfg.write_text("[profile someone-else]\nregion = eu-west-2\n")
        monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
        with pytest.raises(CredentialError, match="profile claude-code-publish not found"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    @pytest.mark.parametrize("exc", [UnauthorizedSSOTokenError(),
                                     TokenRetrievalError(provider="sso", error_msg="expired")])
    def test_sso_login_needed(self, monkeypatch, exc):
        _patch_session(monkeypatch, _Resolved(exc=exc))
        with pytest.raises(CredentialError, match="aws sso login --profile claude-code-publish"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_cache_write_failure_asks_for_login(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(exc=PermissionError(13, "Permission denied")))
        with pytest.raises(CredentialError, match="could not be refreshed here.*aws sso login"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_no_credentials_at_all(self, monkeypatch):
        _patch_session(monkeypatch, None)
        with pytest.raises(CredentialError, match="SSO login needed"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_refuses_long_lived_keys(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(_Frozen(token=None)))
        with pytest.raises(IdentityMismatch, match="long-lived keys"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_other_failure_reports_class_only(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(exc=RuntimeError("secret detail")))
        with pytest.raises(CredentialError) as info:
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")
        assert "RuntimeError" in str(info.value) and "secret detail" not in str(info.value)

    def test_sso_unreadable_config(self, monkeypatch, tmp_path):
        cfg = tmp_path / "aws-config"
        cfg.write_text("[profile claude-code-publish\nnot ini")
        monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
        with pytest.raises(CredentialError, match="cannot read the AWS config: ConfigParseError"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_real_profile_without_login(self, monkeypatch, tmp_path):
        """A real botocore SSO profile with no cached token asks for a login, without network."""
        _write_profile(monkeypatch, tmp_path)
        with pytest.raises(CredentialError, match="SSO login needed"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_ignores_a_developers_real_token_cache(self, monkeypatch, tmp_path):
        """The token botocore would find under the real ~/.aws/sso/cache is out of reach."""
        _write_profile(monkeypatch, tmp_path)
        assert botocore.tokens.SSOTokenProvider._SSO_TOKEN_CACHE_DIR.startswith(str(tmp_path))
        assert botocore.credentials.SSOProvider._SSO_TOKEN_CACHE_DIR.startswith(str(tmp_path))

    def test_sso_role_credentials_ignore_endpoint_overrides(self, monkeypatch, tmp_path, sso_cache_dir):
        """The SSO bearer token only ever goes to the regional SSO portal."""
        _override_endpoints(monkeypatch, tmp_path)
        _cache_token(sso_cache_dir, 8 * 3600)
        seen = []
        _fake_aws(monkeypatch, seen)
        assert cr.load_sso_credentials("claude-code-publish", "eu-west-2") == CREDS
        assert seen == [(EXPECTED_HOSTS["GetRoleCredentials"], "GetRoleCredentials")]

    def test_sso_token_refresh_ignores_endpoint_overrides(self, monkeypatch, tmp_path, sso_cache_dir):
        """A refresh sends the refresh token only to the regional SSO-OIDC endpoint."""
        _override_endpoints(monkeypatch, tmp_path)
        _cache_token(sso_cache_dir, 300, clientId="cid", clientSecret="csecret",
                     refreshToken="refresh-1", registrationExpiresAt="2099-01-01T00:00:00Z")
        seen = []
        _fake_aws(monkeypatch, seen)
        assert cr.load_sso_credentials("claude-code-publish", "eu-west-2") == CREDS
        assert seen == [(EXPECTED_HOSTS["CreateToken"], "CreateToken"),
                        (EXPECTED_HOSTS["GetRoleCredentials"], "GetRoleCredentials")]

    @pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                        reason="root can write a read-only directory")
    def test_sso_refresh_in_a_read_only_cache_asks_for_login(self, monkeypatch, tmp_path, sso_cache_dir):
        """Claude Code's sandbox: the refresh succeeds but the new token cannot be written back."""
        _write_profile(monkeypatch, tmp_path)
        _cache_token(sso_cache_dir, 300, clientId="cid", clientSecret="csecret",
                     refreshToken="refresh-1", registrationExpiresAt="2099-01-01T00:00:00Z")
        seen = []
        _fake_aws(monkeypatch, seen)
        sso_cache_dir.chmod(0o500)
        try:
            with pytest.raises(CredentialError, match="could not be refreshed here.*aws sso login"):
                cr.load_sso_credentials("claude-code-publish", "eu-west-2")
        finally:
            sso_cache_dir.chmod(0o700)
        assert seen == [(EXPECTED_HOSTS["CreateToken"], "CreateToken")]

    def test_sso_identity_accepted(self):
        client, stubber = sts_stub(signed=True)
        expect_caller(stubber, SSO_ARN)
        with stubber:
            assert cr.check_sso_identity(client, AUTH) == SSO_ARN

    @pytest.mark.parametrize("arn", [
        ADMIN_ARN,
        SSO_ARN.replace(ACCOUNT, "111122223333"),
        f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_claude-code-publish_x_0a1b2c3d4e5f6789/u",
        f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_claude-code-publish_0A1B/u",
        f"arn:aws:iam::{ACCOUNT}:user/someone",
    ])
    def test_sso_identity_refused(self, arn):
        client, stubber = sts_stub(signed=True)
        expect_caller(stubber, arn)
        with stubber, pytest.raises(IdentityMismatch) as info:
            cr.check_sso_identity(client, AUTH)
        assert "refusing to publish" in str(info.value)
        assert "user@example.org" not in str(info.value)

    def test_sso_identity_sts_failure(self):
        client, stubber = sts_stub(signed=True)
        stubber.add_client_error("get_caller_identity", "ExpiredToken", "expired")
        with stubber, pytest.raises(CredentialError, match="GetCallerIdentity failed: ExpiredToken"):
            cr.check_sso_identity(client, AUTH)
