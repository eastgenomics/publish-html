"""Short-lived AWS credentials for the two publishers.

A DNAnexus job exchanges its job identity token for 900-second role credentials. A person's
Identity Center profile gives role credentials, which are accepted only for the target's
permission set in the target's account.

No function here prints or logs a token or credential, and the job identity token is never
returned. The :class:`Credentials` they return hold secret values (the session token among them):
callers must not log or serialise them. Errors raised here chain the original botocore exception
as ``__cause__``, whose message may echo request data, so library callers should not print raw
tracebacks. (For any exception raised while loading the config or publishing, the CLI prints one
``ERROR:`` line, with no traceback and no chained cause.)
"""

from __future__ import annotations

import re

from .aws import aws_error_code
from .errors import CredentialError, IdentityMismatch
from .models import Credentials, SsoProfileAuth

CREDENTIAL_SECONDS = 900  # STS minimum; the upload takes seconds
SESSION_NAME_RE = re.compile(r"[^\w+=,.@-]")


def session_name(raw: str) -> str:
    r"""Return a valid STS ``RoleSessionName`` made from ``raw`` (normally the DNAnexus job ID).

    Characters outside ``[\w+=,.@-]`` become ``_`` and the result is cut to 64 characters. If
    fewer than two characters remain, return ``"publish-html"``.
    """
    name = SESSION_NAME_RE.sub("_", raw or "")[:64]
    return name if len(name) >= 2 else "publish-html"


def web_identity_credentials(sts_client, role_arn: str, token: str, name: str) -> Credentials:
    """Exchange a DNAnexus job identity token for 15-minute role credentials.

    Call ``AssumeRoleWithWebIdentity`` on ``sts_client`` for ``role_arn`` with session ``name``
    and ``DurationSeconds=900``. Raise :class:`CredentialError` if STS refuses or the call
    fails; its message has only the summary from :func:`aws_error_code`, never the AWS message.
    """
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


def _login_needed(profile: str, why: str = "") -> CredentialError:
    """Return the error that tells the user to run ``aws sso login`` for ``profile``."""
    return CredentialError(f"SSO login needed{why}: run  aws sso login --profile {profile}")


def _open_session(profile: str, region: str):
    """Return a boto3 session for ``profile`` whose every client ignores configured endpoints.

    botocore builds its own SSO and SSO-OIDC clients to fetch role credentials and refresh the
    SSO token. Those clients carry the SSO bearer and refresh tokens, so they must not follow an
    ``AWS_ENDPOINT_URL*`` variable or an ``endpoint_url`` in the AWS config either. Raise
    :class:`CredentialError` if the AWS config can't be parsed or has no such profile.
    """
    import boto3
    import botocore.session
    from botocore.exceptions import BotoCoreError

    core = botocore.session.Session(profile=profile)
    core.set_config_variable("ignore_configured_endpoint_urls", True)
    try:
        profiles = core.available_profiles
    except BotoCoreError as err:
        raise CredentialError(f"cannot read the AWS config: {aws_error_code(err)}") from err
    if profile not in profiles:  # botocore also lands here if it could not open the config file
        raise CredentialError(f"AWS profile {profile} not found in the AWS config; see REFERENCE.md §4")
    return boto3.Session(botocore_session=core, region_name=region)


def load_sso_credentials(profile: str, region: str) -> Credentials:
    """Return the role credentials that the Identity Center ``profile`` gives.

    Raise :class:`CredentialError` asking for ``aws sso login`` if there is no usable SSO login.
    That includes a token botocore refreshed but could not write back to ``~/.aws/sso/cache``,
    as happens in a sandbox where that directory is read-only. Raise :class:`IdentityMismatch`
    if the profile gives long-lived keys rather than role credentials. Any other failure is a
    :class:`CredentialError` with the summary from :func:`aws_error_code` only.
    """
    session = _open_session(profile, region)
    try:
        resolved = session.get_credentials()
        frozen = resolved.get_frozen_credentials() if resolved is not None else None
    except OSError as err:  # the refreshed token could not be written back to the SSO cache
        raise _login_needed(profile, " (the SSO token could not be refreshed here)") from err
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
    """Return the caller ARN if the credentials are the target's permission set, else refuse.

    Call ``GetCallerIdentity`` on ``sts_client`` (signed with the credentials to check). The ARN
    must be an assumed role ``AWSReservedSSO_<permission_set>_<16 hex>`` in ``auth.account_id``.
    Raise :class:`IdentityMismatch` otherwise, naming the role seen but never the session (user)
    name, and :class:`CredentialError` (with the :func:`aws_error_code` summary) if the call
    fails.
    """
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
