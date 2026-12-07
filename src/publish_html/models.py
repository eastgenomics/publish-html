# src/publish_html/models.py
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WebIdentityAuth:
    role_arn: str
    audience: str


@dataclass(frozen=True)
class SsoProfileAuth:
    profile: str
    account_id: str
    permission_set: str


Auth = WebIdentityAuth | SsoProfileAuth


@dataclass(frozen=True)
class Target:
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
    access_key_id: str
    secret_access_key: str
    session_token: str

    def __repr__(self) -> str:
        return "Credentials(<redacted>)"


@dataclass(frozen=True)
class PublishResult:
    url: str
    bucket: str
    key: str
    size: int
    sha256: str
