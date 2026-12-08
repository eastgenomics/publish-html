"""Strict loading of target config files.

Every key is required and no others are allowed, at the top level and in ``auth``; types must
match exactly, ``"TODO"`` placeholders are refused, and string values are checked against the
patterns below. Loading never touches the network or the AWS config files.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .errors import ConfigError
from .models import SsoProfileAuth, Target, WebIdentityAuth

ROLE_ARN_RE = re.compile(r"^arn:aws:iam::\d{12}:role/[\w+=,.@/-]{1,512}$")
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")  # no dots: they break virtual-host TLS
PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
ACCOUNT_RE = re.compile(r"^\d{12}$")
PERMISSION_SET_RE = re.compile(r"^[\w+=,.@-]{1,32}$")
PROFILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_BYTES_LIMIT = 200 * 1024 * 1024

TOP_LEVEL = {
    "auth": dict, "region": str, "bucket": str, "prefix": str, "domain": str,
    "cache_control": str, "include_filename_in_url": bool, "max_bytes": int,
}
AUTH_SCHEMAS = {
    "web_identity": {"method": str, "role_arn": str, "audience": str},
    "sso_profile": {"method": str, "profile": str, "account_id": str, "permission_set": str},
}
TOP_CHECKS = {"region": REGION_RE, "bucket": BUCKET_RE, "prefix": PREFIX_RE, "domain": DOMAIN_RE}
AUTH_CHECKS = {
    "web_identity": {"role_arn": ROLE_ARN_RE},
    "sso_profile": {"profile": PROFILE_RE, "account_id": ACCOUNT_RE,
                    "permission_set": PERMISSION_SET_RE},
}


def _check_shape(obj: dict, schema: dict, where: str) -> None:
    """Raise :class:`ConfigError` unless ``obj`` has exactly the keys and types in ``schema``.

    ``where`` prefixes key names in messages (``""`` or ``"auth."``). A value of ``"TODO"`` is
    refused as a placeholder.
    """
    missing = sorted(set(schema) - set(obj))
    if missing:
        raise ConfigError(f"config is missing keys: {', '.join(where + k for k in missing)}")
    unknown = sorted(set(obj) - set(schema))
    if unknown:
        raise ConfigError(f"config has unknown keys: {', '.join(where + k for k in unknown)}")
    for key, expected in schema.items():
        if type(obj[key]) is not expected:  # exact: a bool is not an int
            raise ConfigError(f"config key {where}{key} must be {expected.__name__}")
    placeholders = sorted(where + k for k, v in obj.items() if v == "TODO")
    if placeholders:
        raise ConfigError(f"config still has placeholder values: {', '.join(placeholders)}")


def _check_patterns(obj: dict, checks: dict, where: str) -> None:
    """Raise :class:`ConfigError` if a value in ``obj`` does not match its pattern in ``checks``."""
    for key, pattern in checks.items():
        if not pattern.match(obj[key]):
            raise ConfigError(f"config key {where}{key} is not valid: {obj[key]!r}")


def load_config(path: str | Path) -> Target:
    """Read and validate the target config at ``path`` and return it as a :class:`Target`.

    ``auth.method`` selects :class:`WebIdentityAuth` or :class:`SsoProfileAuth`. Raise
    :class:`ConfigError` if the file can't be read or parsed, or breaks any rule of the schema
    (REFERENCE.md §2). One known exception: an ``auth.method`` that is a JSON array or object
    raises :class:`TypeError` instead (eastgenomics/publish-html#5).
    """
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as err:
        raise ConfigError(f"cannot read config {path}: {err}") from err
    if not isinstance(raw, dict):
        raise ConfigError("config must be a JSON object")

    _check_shape(raw, TOP_LEVEL, "")
    _check_patterns(raw, TOP_CHECKS, "")
    if not 1 <= raw["max_bytes"] <= MAX_BYTES_LIMIT:
        raise ConfigError(f"config key max_bytes must be between 1 and {MAX_BYTES_LIMIT}")

    auth_raw = raw["auth"]
    method = auth_raw.get("method")
    if method not in AUTH_SCHEMAS:
        raise ConfigError(f"config key auth.method must be one of: {', '.join(AUTH_SCHEMAS)}")
    _check_shape(auth_raw, AUTH_SCHEMAS[method], "auth.")
    _check_patterns(auth_raw, AUTH_CHECKS[method], "auth.")

    if method == "web_identity":
        if not auth_raw["audience"].strip():
            raise ConfigError("config key auth.audience is empty")
        auth = WebIdentityAuth(role_arn=auth_raw["role_arn"], audience=auth_raw["audience"])
    else:
        auth = SsoProfileAuth(profile=auth_raw["profile"], account_id=auth_raw["account_id"],
                              permission_set=auth_raw["permission_set"])

    return Target(auth=auth, **{k: raw[k] for k in TOP_LEVEL if k != "auth"})
