"""The worked examples in specification/DESIGN.md §12, run against the shipped targets/*.json.

Every AWS call goes through the package's real pinned clients; a before-send hook records each
request and answers it, so the hosts, paths and headers on the wire are what is asserted."""

import hashlib
import json
from pathlib import Path

from botocore.awsrequest import AWSResponse

from helpers import ADMIN_ARN, FIXED_ID, SSO_ARN, STS_CREDENTIALS, TOKEN
from publish_html import aws, cli, publisher
from publish_html.models import Credentials

TARGETS = Path(__file__).resolve().parents[1] / "targets"
KEY_ID, SECRET, SESSION = "ASIAEXAMPLEEXAMPLE00", "secret", "session"


class _Raw:
    def __init__(self, body):
        self._body = body

    def stream(self, **_):
        yield self._body


def _text(body):
    return body.decode() if isinstance(body, bytes) else str(body or "")


def _answer(seen, caller_arn=SSO_ARN):
    """A before-send hook: record the request and return a canned AWS response."""

    def hook(request, **_):
        seen.append(request)
        host = request.url.split("/")[2]
        if host.startswith("sts.") and "GetCallerIdentity" in _text(request.body):
            body = (f"<GetCallerIdentityResponse><GetCallerIdentityResult><Arn>{caller_arn}</Arn>"
                    f"<UserId>AROA:u</UserId><Account>{caller_arn.split(':')[4]}</Account>"
                    "</GetCallerIdentityResult></GetCallerIdentityResponse>").encode()
        elif host.startswith("sts."):
            c = STS_CREDENTIALS
            body = ("<AssumeRoleWithWebIdentityResponse><AssumeRoleWithWebIdentityResult><Credentials>"
                    f"<AccessKeyId>{c['AccessKeyId']}</AccessKeyId>"
                    f"<SecretAccessKey>{c['SecretAccessKey']}</SecretAccessKey>"
                    f"<SessionToken>{c['SessionToken']}</SessionToken>"
                    "<Expiration>2026-12-07T12:15:00Z</Expiration></Credentials>"
                    "</AssumeRoleWithWebIdentityResult></AssumeRoleWithWebIdentityResponse>").encode()
        else:
            body = b""
        return AWSResponse(request.url, 200, {}, _Raw(body))

    return hook


def _hooked(factory, seen, **kwargs):
    def build(*args):
        client = factory(*args)
        client.meta.events.register("before-send", _answer(seen, **kwargs))
        return client

    return build


def _header(request, name):
    value = request.headers[name]
    return value.decode() if isinstance(value, bytes) else value


def _form(request):
    return dict(p.split("=", 1) for p in _text(request.body).split("&"))


def test_claude_code_accepted(tmp_path, monkeypatch, capsys):
    page = tmp_path / "depth-summary.html"
    page.write_bytes(b"<!doctype html>" + b"x" * 2033)  # 2,048 bytes
    seen = []
    monkeypatch.setattr(publisher, "load_sso_credentials",
                        lambda profile, region: Credentials(KEY_ID, SECRET, SESSION))
    monkeypatch.setattr(publisher, "signed_sts_client", _hooked(aws.signed_sts_client, seen))
    monkeypatch.setattr(publisher, "s3_client", _hooked(aws.s3_client, seen))
    monkeypatch.setattr(publisher.uuid, "uuid4", lambda: FIXED_ID)

    code = cli.main(["--config", str(TARGETS / "claude-code.json"), "--html", str(page), "--json"])

    out, err = capsys.readouterr()
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "url": f"https://pages.east.genomics-resources.uk/claude/{FIXED_ID}.html",
        "bucket": "binfx-claude-pages", "key": f"claude/{FIXED_ID}.html", "size": 2048,
        "sha256": hashlib.sha256(page.read_bytes()).hexdigest()}
    identity, put = seen
    assert identity.url == "https://sts.eu-west-2.amazonaws.com/"
    assert (put.method, put.url) == (
        "PUT", f"https://binfx-claude-pages.s3.eu-west-2.amazonaws.com/claude/{FIXED_ID}.html")
    assert _header(put, "If-None-Match") == "*"
    assert _header(put, "Content-Type") == "text/html; charset=utf-8"
    assert _header(put, "Cache-Control") == "no-store"


def test_claude_code_refused(html, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(publisher, "load_sso_credentials",
                        lambda profile, region: Credentials(KEY_ID, SECRET, SESSION))
    monkeypatch.setattr(publisher, "signed_sts_client",
                        _hooked(aws.signed_sts_client, seen, caller_arn=ADMIN_ARN))

    def no_s3(region, credentials):
        raise AssertionError("S3 client must not be created")

    monkeypatch.setattr(publisher, "s3_client", no_s3)

    code = cli.main(["--config", str(TARGETS / "claude-code.json"), "--html", str(html)])

    out, err = capsys.readouterr()
    assert (code, out) == (1, "")
    assert err == ("ERROR: refusing to publish: credentials are for role "
                   "AWSReservedSSO_AdministratorAccess_0123456789abcdef, expected "
                   "AWSReservedSSO_claude-code-publish_<16 hex> in account 380277572095\n")
    assert len(seen) == 1  # GetCallerIdentity only


def test_dnanexus_accepted(html, tmp_path, monkeypatch, capsys):
    token_file = tmp_path / "token"
    token_file.write_text(TOKEN + "\n")
    seen = []
    monkeypatch.setattr(publisher, "unsigned_sts_client", _hooked(aws.unsigned_sts_client, seen))
    monkeypatch.setattr(publisher, "s3_client", _hooked(aws.s3_client, seen))
    monkeypatch.setattr(publisher.uuid, "uuid4", lambda: FIXED_ID)

    code = cli.main(["--config", str(TARGETS / "dnanexus.json"), "--html", str(html),
                     "--token-file", str(token_file), "--job-id", "job-ABC123"])

    out, err = capsys.readouterr()
    assert (code, err) == (0, "")
    assert out == f"https://east.genomics-resources.uk/igv/{FIXED_ID}.html\n"
    assume, put = seen
    assert assume.url == "https://sts.eu-west-2.amazonaws.com/"
    assert "Authorization" not in assume.headers
    form = _form(assume)
    assert (form["Action"], form["DurationSeconds"], form["RoleSessionName"]) == (
        "AssumeRoleWithWebIdentity", "900", "job-ABC123")
    assert form["RoleArn"] == "arn%3Aaws%3Aiam%3A%3A380277572095%3Arole%2Feggd-publish-html"
    assert put.url == f"https://cancer-igv.s3.eu-west-2.amazonaws.com/igv/{FIXED_ID}.html"
    assert _header(put, "If-None-Match") == "*"

