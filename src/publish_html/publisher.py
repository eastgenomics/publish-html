"""The publish operation: check the inputs, log in, and upload one page."""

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
    """Publish the HTML file at ``html_path`` to ``target`` and return the result.

    The steps, in order: check the login inputs (a ``web_identity`` target needs a non-blank
    ``token``; an ``sso_profile`` target must not get one), check the file name ends in
    ``.html``, read the file (refusing an empty file or one over ``target.max_bytes``), build the
    key under a new random UUID, get credentials, and upload create-only. On the SSO path the
    identity is checked before any S3 client is created.

    ``job_id`` becomes the STS session name through :func:`session_name` (characters outside
    the allowed set replaced, at most 64 characters, ``"publish-html"`` if blank).
    ``sts_client``, ``s3_client_factory``, ``sso_loader`` and ``object_id`` replace the real
    clients, the SSO loader and the random UUID in tests. Nothing is printed.

    Raise a :class:`PublishError` subclass for every expected failure (inputs, credentials,
    identity, upload). Other exceptions can escape: :class:`ValueError` if ``object_id`` is a
    non-UUID value that is true in a boolean context (a false one such as ``""`` is replaced by a
    random UUID; see eastgenomics/publish-html#5), and a botocore exception if creating a client
    fails, for example on a malformed AWS config file.
    """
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
