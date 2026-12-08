"""The STS and S3 clients the package uses, and helpers for AWS errors and hosts.

Each client made here gets an explicit regional endpoint and ignores configured endpoint
overrides (``AWS_ENDPOINT_URL*`` and ``endpoint_url`` in the AWS config), so tokens, credentials
and page content only ever go to AWS. No other module calls ``boto3.client``. The SSO and SSO-OIDC
clients that botocore creates itself, to load an Identity Center profile's credentials, are not
made here: :mod:`publish_html.credentials` makes them ignore configured overrides too, and they
use botocore's own regional endpoints.
"""

from __future__ import annotations

from .models import Credentials, SsoProfileAuth, Target


def client_options() -> dict:
    """Return a new dict of botocore ``Config`` options for one client.

    The options set 10 s connect and 60 s read timeouts, three standard-mode retries, and
    ``ignore_configured_endpoint_urls``. A new dict is needed for every client, because botocore
    rewrites the ``retries`` dict it is given (``max_attempts`` 3 becomes
    ``total_max_attempts`` 4).
    """
    return dict(
        connect_timeout=10, read_timeout=60,
        retries={"max_attempts": 3, "mode": "standard"},
        ignore_configured_endpoint_urls=True,
    )


def _sts_endpoint(region: str) -> str:
    """Return the regional STS endpoint URL for ``region``."""
    return f"https://sts.{region}.amazonaws.com"


def unsigned_sts_client(region: str):
    """Return an unsigned STS client pinned to the regional endpoint.

    Used for ``AssumeRoleWithWebIdentity``: the job identity token is the credential, so the
    request is not signed.
    """
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        config=Config(signature_version=UNSIGNED, **client_options()))


def signed_sts_client(region: str, credentials: Credentials):
    """Return an STS client that signs with ``credentials``, pinned to the regional endpoint.

    Used for ``GetCallerIdentity`` on credentials already obtained.
    """
    import boto3
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(**client_options()))


def s3_client(region: str, credentials: Credentials):
    """Return an S3 client that signs with ``credentials``, pinned to the regional endpoint.

    It uses virtual-hosted addressing, so requests go to ``<bucket>.s3.<region>.amazonaws.com``.
    """
    import boto3
    from botocore.config import Config

    return boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(s3={"addressing_style": "virtual"}, **client_options()))


def aws_error_code(err: BaseException) -> str:
    """Return a safe summary of an AWS or botocore failure.

    The summary is ``"<Code> (HTTP <status>)"`` (or just the code) when the error carries an AWS
    error response, and the exception's class name otherwise. The error message is never used.
    """
    response = getattr(err, "response", None) or {}
    code = response.get("Error", {}).get("Code")
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    if code:
        return f"{code} (HTTP {status})" if status else code
    return type(err).__name__


def network_hosts(target: Target) -> list[str]:
    """Return the hosts that publishing to ``target`` connects to.

    The list is for network allow-lists (``dxapp.json`` ``access.network``, the Claude Code
    sandbox). An ``sso_profile`` target also reaches the SSO portal and OIDC hosts; these are
    derived from the target's region, which must therefore also be the profile's ``sso_region``.
    """
    region = target.region
    hosts = [f"sts.{region}.amazonaws.com", f"{target.bucket}.s3.{region}.amazonaws.com"]
    if isinstance(target.auth, SsoProfileAuth):
        hosts = [f"portal.sso.{region}.amazonaws.com", f"oidc.{region}.amazonaws.com"] + hosts
    return hosts
