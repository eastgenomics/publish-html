# src/publish_html/aws.py
"""Every boto3 client the package uses. Explicit regional endpoints; configured overrides ignored."""

from __future__ import annotations

from .models import Credentials, SsoProfileAuth, Target


def client_options() -> dict:
    """Fresh options for every client: botocore rewrites the retries dict it is given
    (max_attempts 3 -> total_max_attempts 4), so a shared module-level dict must not be used."""
    return dict(
        connect_timeout=10, read_timeout=60,
        retries={"max_attempts": 3, "mode": "standard"},
        ignore_configured_endpoint_urls=True,
    )


def _sts_endpoint(region: str) -> str:
    return f"https://sts.{region}.amazonaws.com"


def unsigned_sts_client(region: str):
    """For AssumeRoleWithWebIdentity: the token is the credential, so the call is unsigned."""
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        config=Config(signature_version=UNSIGNED, **client_options()))


def signed_sts_client(region: str, credentials: Credentials):
    """For GetCallerIdentity with credentials already obtained."""
    import boto3
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(**client_options()))


def s3_client(region: str, credentials: Credentials):
    import boto3
    from botocore.config import Config

    return boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(s3={"addressing_style": "virtual"}, **client_options()))


def aws_error_code(err: BaseException) -> str:
    """Service error code and HTTP status, or the exception class. Never the message."""
    response = getattr(err, "response", None) or {}
    code = response.get("Error", {}).get("Code")
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    if code:
        return f"{code} (HTTP {status})" if status else code
    return type(err).__name__


def network_hosts(target: Target) -> list[str]:
    """Hosts this target's calls reach (for dxapp.json access.network and sandbox allow-lists)."""
    region = target.region
    hosts = [f"sts.{region}.amazonaws.com", f"{target.bucket}.s3.{region}.amazonaws.com"]
    if isinstance(target.auth, SsoProfileAuth):
        hosts = [f"portal.sso.{region}.amazonaws.com", f"oidc.{region}.amazonaws.com"] + hosts
    return hosts
