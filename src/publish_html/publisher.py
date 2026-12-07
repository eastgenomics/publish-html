# src/publish_html/publisher.py
"""The six-step publish: inputs, name, file, key, credentials, upload."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from .aws import s3_client, signed_sts_client, unsigned_sts_client
from .credentials import check_sso_identity, load_sso_credentials, session_name, web_identity_credentials
from .errors import InputError
from .keys import build_key, build_url, safe_filename
from .models import PublishResult, Target, WebIdentityAuth
from .uploader import upload


def publish(html_path, target: Target, *, token: str | None = None, job_id: str = "",
            sts_client=None, s3_client_factory=None, sso_loader=None,
            object_id=None) -> PublishResult:
    """Upload html_path to target and return the result. Raises PublishError on any failure."""
    auth = target.auth
    path = Path(html_path)

    # 1. login inputs
    if isinstance(auth, WebIdentityAuth):
        if not token or not token.strip():
            raise InputError("job identity token is empty")
    elif token is not None:
        raise InputError("a token was given, but this target logs in with an SSO profile")

    # 2. name
    safe_filename(path.name)

    # 3. file
    try:
        size = path.stat().st_size
        if size > target.max_bytes:
            raise InputError(f"{path} is {size} bytes; the limit is {target.max_bytes}")
        body = path.read_bytes()
    except OSError as err:
        raise InputError(f"cannot read {path}: {err}") from err
    if not body:
        raise InputError(f"{path} is empty")

    # 4. key
    key = build_key(target.prefix, path.name, object_id or uuid.uuid4(),
                    target.include_filename_in_url)

    # 5. credentials
    if isinstance(auth, WebIdentityAuth):
        creds = web_identity_credentials(sts_client or unsigned_sts_client(target.region),
                                         auth.role_arn, token.strip(), session_name(job_id))
    else:
        creds = (sso_loader or load_sso_credentials)(auth.profile, target.region)
        check_sso_identity(sts_client or signed_sts_client(target.region, creds), auth)

    # 6. upload and result
    upload((s3_client_factory or s3_client)(target.region, creds), body, target.bucket, key,
           target.cache_control)
    return PublishResult(url=build_url(target.domain, key), bucket=target.bucket, key=key,
                         size=len(body), sha256=hashlib.sha256(body).hexdigest())
