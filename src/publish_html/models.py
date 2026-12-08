"""Frozen dataclasses passed between the modules. No I/O."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WebIdentityAuth:
    """Login for a DNAnexus job: exchange its job identity token for role credentials.

    ``role_arn`` is the IAM role to assume. ``audience`` is the ``aud`` claim the job requests in
    its token, which the role's trust policy checks.
    """

    role_arn: str
    audience: str


@dataclass(frozen=True)
class SsoProfileAuth:
    """Login for a person: an IAM Identity Center profile in ``~/.aws/config``.

    The credentials it gives are accepted only for the role
    ``AWSReservedSSO_<permission_set>_<16 hex>`` in account ``account_id``.
    """

    profile: str
    account_id: str
    permission_set: str


Auth = WebIdentityAuth | SsoProfileAuth
"""Either login method; ``Target.auth`` holds one."""


@dataclass(frozen=True)
class Target:
    """Where a page is published, and how the publisher logs in (one target config file).

    The page goes to ``s3://<bucket>/<prefix>/...`` in ``region`` and is served at
    ``https://<domain>/<prefix>/...``. Objects are sent with ``cache_control`` as their
    ``Cache-Control``. ``include_filename_in_url`` adds the file name after the UUID in the key.
    Files larger than ``max_bytes`` are refused.
    """

    auth: Auth
    region: str
    bucket: str
    prefix: str
    domain: str
    cache_control: str
    include_filename_in_url: bool
    max_bytes: int


@dataclass(frozen=True, repr=False)
class Credentials:
    """Short-lived AWS role credentials; every field is secret.

    ``repr()`` (and so ``str()`` and f-strings) shows a fixed placeholder, but the fields
    themselves, and ``dataclasses.asdict()``, expose the values: never log or serialise them.
    """

    access_key_id: str
    secret_access_key: str
    session_token: str

    def __repr__(self) -> str:
        """Return a fixed placeholder, so the values never reach logs or tracebacks."""
        return "Credentials(<redacted>)"


@dataclass(frozen=True)
class PublishResult:
    """What a publish produced: the page URL, where it is stored, its size and its SHA-256."""

    url: str
    bucket: str
    key: str
    size: int
    sha256: str
