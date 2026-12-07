# src/publish_html/keys.py
import re
import uuid
from pathlib import Path
from urllib.parse import quote

from .errors import InputError

UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def safe_filename(name: str) -> str:
    """Base name with anything outside [A-Za-z0-9._-] replaced; must end in .html."""
    base = UNSAFE_FILENAME_RE.sub("_", Path(name).name).lstrip(".")
    if len(base) <= len(".html") or not base.lower().endswith(".html"):
        raise InputError(f"input file name must end in .html: {name!r}")
    return base


def build_key(prefix: str, filename: str, object_id, include_filename: bool) -> str:
    """S3 key: <prefix>/<uuid>.html, or <prefix>/<uuid>/<safe filename>."""
    object_id = str(uuid.UUID(str(object_id)))  # rejects anything that is not a UUID
    if include_filename:
        return f"{prefix}/{object_id}/{safe_filename(filename)}"
    return f"{prefix}/{object_id}.html"


def build_url(domain: str, key: str) -> str:
    return f"https://{domain}/{quote(key, safe='/')}"
