# src/publish_html/cli.py
"""publish-html: publish one HTML file and print its URL.

A publish failure is one redacted ERROR line on stderr (exit 1); argparse reports bad flags itself
(usage text, exit 2)."""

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
    sys.exit(main())
