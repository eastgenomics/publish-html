"""Object keys and URLs for published pages (ported from eggd_publish_html)."""

import re
import uuid
from pathlib import Path
from urllib.parse import quote

from .errors import InputError

UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def safe_filename(name: str) -> str:
    """Return the base name of ``name`` made safe for an S3 key and a URL.

    Directories are dropped, every character outside ``[A-Za-z0-9._-]`` becomes ``_``, and
    leading dots are removed. Raise :class:`InputError` unless the result ends in ``.html``
    (in any case) and has a name before it.
    """
    base = UNSAFE_FILENAME_RE.sub("_", Path(name).name).lstrip(".")
    if len(base) <= len(".html") or not base.lower().endswith(".html"):
        raise InputError(f"input file name must end in .html: {name!r}")
    return base


def build_key(prefix: str, filename: str, object_id, include_filename: bool) -> str:
    """Return the S3 key for a page.

    The key is ``<prefix>/<uuid>.html``, or ``<prefix>/<uuid>/<safe filename>`` when
    ``include_filename`` is true. Raise :class:`ValueError` if ``object_id`` is not a UUID, so a
    caller can never choose an arbitrary key.
    """
    object_id = str(uuid.UUID(str(object_id)))  # rejects anything that is not a UUID
    if include_filename:
        return f"{prefix}/{object_id}/{safe_filename(filename)}"
    return f"{prefix}/{object_id}.html"


def build_url(domain: str, key: str) -> str:
    """Return the HTTPS URL of ``key`` on ``domain``, with the key percent-encoded."""
    return f"https://{domain}/{quote(key, safe='/')}"
