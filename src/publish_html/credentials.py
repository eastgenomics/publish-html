# src/publish_html/credentials.py
"""Short-lived credentials: DNAnexus web identity, or an SSO profile checked against its target."""

from __future__ import annotations

import re

from .aws import aws_error_code
from .errors import CredentialError, IdentityMismatch
from .models import Credentials, SsoProfileAuth

CREDENTIAL_SECONDS = 900  # STS minimum; the upload takes seconds
SESSION_NAME_RE = re.compile(r"[^\w+=,.@-]")


def session_name(raw: str) -> str:
    """STS RoleSessionName: 2-64 chars of [\\w+=,.@-]. Normally the DNAnexus job ID."""
    name = SESSION_NAME_RE.sub("_", raw or "")[:64]
    return name if len(name) >= 2 else "publish-html"


def web_identity_credentials(sts_client, role_arn: str, token: str, name: str) -> Credentials:
    """Exchange a DNAnexus job identity token for 15-minute role credentials."""
    try:
        response = sts_client.assume_role_with_web_identity(
            RoleArn=role_arn, RoleSessionName=name, WebIdentityToken=token,
            DurationSeconds=CREDENTIAL_SECONDS,
        )
    except Exception as err:  # noqa: BLE001 - botocore raises several unrelated classes
        raise CredentialError(
            f"sts:AssumeRoleWithWebIdentity failed: {aws_error_code(err)}") from err
    c = response["Credentials"]
    return Credentials(c["AccessKeyId"], c["SecretAccessKey"], c["SessionToken"])


CALLER_ARN_RE = re.compile(r"^arn:aws:sts::(\d{12}):assumed-role/([^/]+)/.+$")
LOGIN_NEEDED = {
    "SSOTokenLoadError", "UnauthorizedSSOTokenError", "TokenRetrievalError",
    "SSOError", "NoCredentialsError", "PendingAuthorizationExpiredError",
}


def _login_needed(profile: str) -> CredentialError:
    return CredentialError(f"SSO login needed: run  aws sso login --profile {profile}")


def load_sso_credentials(profile: str, region: str) -> Credentials:
    """Role credentials for an Identity Center profile. Never writes to ~/.aws."""
    import boto3
    from botocore.exceptions import ProfileNotFound

    try:
        session = boto3.Session(profile_name=profile, region_name=region)
    except ProfileNotFound as err:
        raise CredentialError(f"AWS profile {profile} not found; see REFERENCE.md §4") from err
    try:
        resolved = session.get_credentials()
        frozen = resolved.get_frozen_credentials() if resolved is not None else None
    except Exception as err:  # noqa: BLE001 - botocore's SSO errors share no useful base class
        if type(err).__name__ in LOGIN_NEEDED:
            raise _login_needed(profile) from err
        raise CredentialError(f"loading SSO credentials failed: {aws_error_code(err)}") from err
    if frozen is None:
        raise _login_needed(profile)
    if not frozen.token:
        raise IdentityMismatch(f"profile {profile} gives long-lived keys, not SSO role credentials")
    return Credentials(frozen.access_key, frozen.secret_key, frozen.token)


def check_sso_identity(sts_client, auth: SsoProfileAuth) -> str:
    """Refuse credentials that are not the target's permission set in the target's account."""
    try:
        arn = sts_client.get_caller_identity()["Arn"]
    except Exception as err:  # noqa: BLE001 - botocore raises several unrelated classes
        raise CredentialError(f"sts:GetCallerIdentity failed: {aws_error_code(err)}") from err
    expected = re.compile(rf"AWSReservedSSO_{re.escape(auth.permission_set)}_[0-9a-f]{{16}}")
    match = CALLER_ARN_RE.fullmatch(arn)
    role = match.group(2) if match else "<not an assumed role>"
    if not match or match.group(1) != auth.account_id or not expected.fullmatch(role):
        raise IdentityMismatch(
            f"refusing to publish: credentials are for role {role}, expected "
            f"AWSReservedSSO_{auth.permission_set}_<16 hex> in account {auth.account_id}")
    return arn
