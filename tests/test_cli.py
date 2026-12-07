# tests/test_cli.py
import json

import pytest

from helpers import CREDS, SSO_ARN, SSO_CONFIG, TOKEN, WEB_CONFIG, s3_stub, sts_stub, write_config
from publish_html import cli, publisher
from publish_html.models import PublishResult

RESULT = PublishResult("https://viewer.example.nhs.uk/dx/x.html", "cuh-test-viewer", "dx/x.html",
                       10, "0" * 64)


def _token_file(tmp_path, text=TOKEN):
    path = tmp_path / "token"
    path.write_text(text)
    return path


def _web_args(tmp_path, html, token_file, *extra):
    return ["--html", str(html), "--config", str(write_config(tmp_path, WEB_CONFIG)),
            "--token-file", str(token_file), "--job-id", "job-x", *extra]


def test_prints_only_the_url(tmp_path, html, capsys, monkeypatch):
    monkeypatch.setattr(publisher, "publish", lambda *a, **k: RESULT)
    assert cli.main(_web_args(tmp_path, html, _token_file(tmp_path))) == 0
    assert capsys.readouterr().out == RESULT.url + "\n"


def test_json_output(tmp_path, html, capsys, monkeypatch):
    monkeypatch.setattr(publisher, "publish", lambda *a, **k: RESULT)
    assert cli.main(_web_args(tmp_path, html, _token_file(tmp_path), "--json")) == 0
    assert json.loads(capsys.readouterr().out) == {
        "url": RESULT.url, "bucket": "cuh-test-viewer", "key": "dx/x.html",
        "size": 10, "sha256": "0" * 64}


def test_redacts_a_token_echoed_in_an_error(tmp_path, html, capsys, monkeypatch):
    secret = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJlY2hvIn0.ZWNob2VkLXNpZ25hdHVyZQ"
    sts, stubber = sts_stub()
    stubber.add_client_error("assume_role_with_web_identity", "InvalidIdentityToken",
                             f"bad token {secret} and a JWT-shaped eyJabcd.eyJefgh.sig")
    monkeypatch.setattr(publisher, "unsigned_sts_client", lambda region: sts)
    with stubber:
        code = cli.main(_web_args(tmp_path, html, _token_file(tmp_path, secret)))
    out, err = capsys.readouterr()
    assert code == 1 and secret not in out + err
    assert "eyJabcd.eyJefgh" not in err and "bad token" not in err
    assert "InvalidIdentityToken" in err


def test_unexpected_exception_shows_class_only(tmp_path, html, capsys, monkeypatch):
    secret = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1bmV4cCJ9.dW5leHBlY3RlZA"

    def boom(*args, **kwargs):
        raise RuntimeError(f"something with {secret}")

    monkeypatch.setattr(publisher, "publish", boom)
    code = cli.main(_web_args(tmp_path, html, _token_file(tmp_path, secret)))
    out, err = capsys.readouterr()
    assert code == 1 and out == ""
    assert "unexpected RuntimeError (message not shown)" in err
    assert secret not in err and "something with" not in err


def test_placeholder_config(tmp_path, html, capsys):
    config = write_config(tmp_path, WEB_CONFIG, bucket="TODO")
    code = cli.main(["--html", str(html), "--config", str(config),
                     "--token-file", str(_token_file(tmp_path, "secret-token-value"))])
    out, err = capsys.readouterr()
    assert code == 1 and out == "" and "placeholder" in err
    assert "secret-token-value" not in out + err


def test_sts_failure_without_leaking_the_token(tmp_path, html, capsys, monkeypatch):
    secret = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJzZWNyZXQifQ.c2lnbmF0dXJlLXNlY3JldA"
    sts, stubber = sts_stub()
    stubber.add_client_error(
        "assume_role_with_web_identity", "AccessDenied", "Not authorized",
        expected_params={"RoleArn": WEB_CONFIG["auth"]["role_arn"], "RoleSessionName": "job-x",
                         "WebIdentityToken": secret, "DurationSeconds": 900})
    monkeypatch.setattr(publisher, "unsigned_sts_client", lambda region: sts)
    with stubber:
        code = cli.main(_web_args(tmp_path, html, _token_file(tmp_path, secret + "\n")))
    out, err = capsys.readouterr()
    assert code == 1 and out == "" and "AccessDenied" in err and secret not in out + err
    stubber.assert_no_pending_responses()


def test_missing_token_file(tmp_path, html, capsys):
    code = cli.main(_web_args(tmp_path, html, tmp_path / "absent"))
    assert code == 1 and "cannot read token file" in capsys.readouterr().err


def test_web_target_needs_token_file(tmp_path, html, capsys):
    code = cli.main(["--html", str(html), "--config", str(write_config(tmp_path, WEB_CONFIG))])
    assert code == 1 and "--token-file is required" in capsys.readouterr().err


def test_sso_target_refuses_token_file(tmp_path, html, capsys):
    code = cli.main(["--html", str(html), "--config", str(write_config(tmp_path, SSO_CONFIG)),
                     "--token-file", str(_token_file(tmp_path))])
    assert code == 1 and "only for web_identity" in capsys.readouterr().err


def test_sso_end_to_end(tmp_path, html, capsys, monkeypatch):
    sts, sts_stubber = sts_stub(signed=True)
    sts_stubber.add_response("get_caller_identity",
                             {"UserId": "AROA:u", "Account": "380277572095", "Arn": SSO_ARN}, {})
    s3, s3_stubber = s3_stub()
    s3_stubber.add_response("put_object", {})
    monkeypatch.setattr(publisher, "load_sso_credentials", lambda p, r: CREDS)
    monkeypatch.setattr(publisher, "signed_sts_client", lambda r, c: sts)
    monkeypatch.setattr(publisher, "s3_client", lambda r, c: s3)
    with sts_stubber, s3_stubber:
        code = cli.main(["--html", str(html), "--config", str(write_config(tmp_path, SSO_CONFIG)),
                         "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["url"].startswith("https://pages.example.nhs.uk/claude/")


def test_entry_exits_with_main_status(monkeypatch):
    monkeypatch.setattr(cli, "main", lambda argv=None: 1)
    with pytest.raises(SystemExit) as info:
        cli.entry()
    assert info.value.code == 1
