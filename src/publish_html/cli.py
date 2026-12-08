"""The ``publish-html`` command: publish one HTML file and print its URL.

A failed publish prints one redacted ``ERROR:`` line on stderr and exits 1, with no traceback;
argparse reports bad flags itself (usage text, exit 2).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import publisher
from .config import load_config
from .errors import InputError, PublishError
from .models import WebIdentityAuth
from .redact import redact


def parse_args(argv) -> argparse.Namespace:
    """Parse the command line (``sys.argv[1:]`` when ``argv`` is None).

    There is no flag to choose an object key or ID, and the token is only ever read from
    ``--token-file``.
    """
    parser = argparse.ArgumentParser(
        prog="publish-html",
        description="Publish one HTML file to the hospital-network-only site and print its URL.")
    parser.add_argument("--html", required=True, help="HTML file to publish")
    parser.add_argument("--config", required=True, help="target config JSON")
    parser.add_argument("--token-file", help="DNAnexus job identity token (web_identity targets only)")
    parser.add_argument("--job-id", default="", help="DNAnexus job ID, used as the STS session name")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """Run the command and return its exit status: 0 on success, 1 if the publish failed.

    Load the target config, read the token file for a ``web_identity`` target (it is refused for
    an ``sso_profile`` target), and call :func:`publisher.publish`. On success print the URL, or
    the whole result as one JSON line with ``--json``. If loading, reading or publishing raises a
    :class:`PublishError`, print ``ERROR: <message>`` with the token and anything JWT-shaped
    redacted; for any other exception there, print only its class name. Bad flags make argparse
    exit with status 2 (:class:`SystemExit`), and an error writing the result to stdout is not
    caught.
    """
    args = parse_args(argv)
    token = None
    try:
        target = load_config(args.config)
        if isinstance(target.auth, WebIdentityAuth):
            if not args.token_file:
                raise InputError("--token-file is required for a web_identity target")
            try:
                token = Path(args.token_file).read_text()
            except OSError as err:
                raise InputError(f"cannot read token file: {err}") from err
        elif args.token_file:
            raise InputError("--token-file is only for web_identity targets")
        result = publisher.publish(args.html, target, token=token, job_id=args.job_id)
    except PublishError as err:
        message = redact(err, token)
        print(f"ERROR: {message}", file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001 - last line of defence: never print a traceback
        print(f"ERROR: unexpected {type(err).__name__} (message not shown)", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result)) if args.json else result.url)
    return 0


def entry() -> None:
    """Run :func:`main` and exit with its status (the ``publish-html`` console script)."""
    sys.exit(main())
