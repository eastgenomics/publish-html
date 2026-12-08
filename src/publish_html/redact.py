"""Redaction of the job identity token from messages (ported from eggd_publish_html)."""

import re

# Anything shaped like a JWT, or a fragment of one, is removed from messages. A JWT's header is
# base64url JSON, so it always starts "ey" ('{' encodes to "ey"): any "ey..." run of 12+
# characters, with or without further ".segments", is removed; so is any run of three
# dot-separated base64url segments of 8+ characters. (Ported unchanged from eggd_publish_html.)
JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])ey[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)*"
    r"|(?<![A-Za-z0-9_-])ey[A-Za-z0-9_-]{10,}"
    r"|(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
)


def redact(text, secret: str | None = None) -> str:
    """Return ``text`` as a string with the token and anything JWT-shaped replaced.

    ``secret`` (stripped of surrounding whitespace) and every match of :data:`JWT_RE` become
    ``<redacted-token>``. Used on every error message before it is printed.
    """
    text = str(text)
    if secret and secret.strip():
        text = text.replace(secret.strip(), "<redacted-token>")
    return JWT_RE.sub("<redacted-token>", text)
