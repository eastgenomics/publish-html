# tests/test_credentials.py
import boto3
import pytest
from botocore.exceptions import ProfileNotFound, TokenRetrievalError, UnauthorizedSSOTokenError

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


def _patch_session(monkeypatch, resolved=None, exc=None):
    class _Session:
        def __init__(self, profile_name=None, region_name=None):
            if exc:
                raise exc
            assert profile_name == "claude-code-publish"

        def get_credentials(self):
            return resolved

    monkeypatch.setattr(boto3, "Session", _Session)


class TestSso:
    def test_sso_loads_credentials(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(_Frozen()))
        assert cr.load_sso_credentials("claude-code-publish", "eu-west-2") == CREDS

    def test_sso_profile_missing(self, monkeypatch):
        _patch_session(monkeypatch, exc=ProfileNotFound(profile="claude-code-publish"))
        with pytest.raises(CredentialError, match="profile claude-code-publish not found"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    @pytest.mark.parametrize("exc", [UnauthorizedSSOTokenError(),
                                     TokenRetrievalError(provider="sso", error_msg="expired")])
    def test_sso_login_needed(self, monkeypatch, exc):
        _patch_session(monkeypatch, _Resolved(exc=exc))
        with pytest.raises(CredentialError, match="aws sso login --profile claude-code-publish"):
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

    def test_sso_real_profile_without_login(self, monkeypatch, tmp_path):
        """A real botocore SSO profile with no cached token asks for a login, without network."""
        cfg = tmp_path / "aws-config"
        cfg.write_text(
            "[profile claude-code-publish]\nsso_session = s\nsso_account_id = 380277572095\n"
            "sso_role_name = claude-code-publish\nregion = eu-west-2\n\n"
            "[sso-session s]\nsso_start_url = https://example.awsapps.com/start\n"
            "sso_region = eu-west-2\n")
        monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
        with pytest.raises(CredentialError, match="SSO login needed"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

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
