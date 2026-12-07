# tests/test_publisher.py
import dataclasses
import hashlib

import pytest

from helpers import (
    ADMIN_ARN,
    CREDS,
    FIXED_ID,
    SSO_ARN,
    SSO_CONFIG,
    STS_CREDENTIALS,
    TOKEN,
    WEB_CONFIG,
    expect_assume_role,
    expect_caller,
    s3_stub,
    sts_stub,
    write_config,
)
from publish_html.config import load_config
from publish_html.errors import CredentialError, IdentityMismatch, InputError
from publish_html.publisher import publish


@pytest.fixture
def web(tmp_path):
    return load_config(write_config(tmp_path, WEB_CONFIG))


@pytest.fixture
def sso(tmp_path):
    return load_config(write_config(tmp_path, SSO_CONFIG))


def _expect_put(stubber, bucket, key, body):
    stubber.add_response("put_object", {}, {
        "Bucket": bucket, "Key": key, "Body": body, "ContentType": "text/html; charset=utf-8",
        "CacheControl": "no-store", "IfNoneMatch": "*"})


# ---------------------------------------------------------------- DNAnexus (ported)

def test_web_end_to_end(html, web):
    sts, sts_stubber = sts_stub()
    expect_assume_role(sts_stubber)
    s3, s3_stubber = s3_stub()
    _expect_put(s3_stubber, "cuh-test-viewer", f"dx/{FIXED_ID}.html", html.read_bytes())
    received = {}

    def factory(region, credentials):
        received.update(region=region, credentials=credentials)
        return s3

    with sts_stubber, s3_stubber:
        result = publish(html, web, token=TOKEN + "\n", job_id="job-ABC123",
                         sts_client=sts, s3_client_factory=factory, object_id=FIXED_ID)
    assert result.url == f"https://viewer.example.nhs.uk/dx/{FIXED_ID}.html"
    assert received == {"region": "eu-west-2", "credentials": CREDS}
    assert result.sha256 == hashlib.sha256(html.read_bytes()).hexdigest()
    assert result.size == len(html.read_bytes())
    sts_stubber.assert_no_pending_responses()
    s3_stubber.assert_no_pending_responses()


def test_web_with_filename_in_url(html, web):
    sts, sts_stubber = sts_stub()
    expect_assume_role(sts_stubber)
    s3, s3_stubber = s3_stub()
    s3_stubber.add_response("put_object", {})
    target = dataclasses.replace(web, include_filename_in_url=True)
    with sts_stubber, s3_stubber:
        result = publish(html, target, token=TOKEN, job_id="job-ABC123", sts_client=sts,
                         s3_client_factory=lambda r, c: s3, object_id=FIXED_ID)
    assert result.url == f"https://viewer.example.nhs.uk/dx/{FIXED_ID}/{html.name}"


def test_web_new_uuid_each_time(html, web):
    urls = set()
    for _ in range(2):
        sts, sts_stubber = sts_stub()
        expect_assume_role(sts_stubber)
        s3, s3_stubber = s3_stub()
        s3_stubber.add_response("put_object", {})
        with sts_stubber, s3_stubber:
            urls.add(publish(html, web, token=TOKEN, job_id="job-ABC123", sts_client=sts,
                             s3_client_factory=lambda r, c, s3=s3: s3).url)
    assert len(urls) == 2


def test_web_rejects_empty_token(html, web):
    with pytest.raises(InputError, match="token is empty"):
        publish(html, web, token=" \n", sts_client=object(), s3_client_factory=object())


def test_rejects_empty_file(tmp_path, web):
    empty = tmp_path / "empty.html"
    empty.write_bytes(b"")
    with pytest.raises(InputError, match="is empty"):
        publish(empty, web, token=TOKEN, sts_client=object(), s3_client_factory=object())


def test_rejects_oversized_file(html, web):
    target = dataclasses.replace(web, max_bytes=html.stat().st_size - 1)
    with pytest.raises(InputError, match="the limit is"):
        publish(html, target, token=TOKEN, sts_client=object(), s3_client_factory=object())


def test_rejects_non_html_name_even_without_filename_in_url(tmp_path, web):
    page = tmp_path / "report.txt"
    page.write_text("<html></html>")
    with pytest.raises(InputError, match="must end in .html"):
        publish(page, web, token=TOKEN, sts_client=object(), s3_client_factory=object())


def test_web_no_upload_when_sts_refuses(html, web):
    sts, sts_stubber = sts_stub()
    sts_stubber.add_client_error("assume_role_with_web_identity", "AccessDenied", "no")

    def factory(region, credentials):
        raise AssertionError("S3 client must not be created")

    with sts_stubber, pytest.raises(CredentialError):
        publish(html, web, token=TOKEN, job_id="job-ABC123", sts_client=sts,
                s3_client_factory=factory, object_id=FIXED_ID)


# ---------------------------------------------------------------- Claude Code (golden examples)

def test_sso_golden_accepted(tmp_path, sso):
    page = tmp_path / "depth-summary.html"
    page.write_bytes(b"<!doctype html>" + b"x" * 2033)  # 2,048 bytes
    sts, sts_stubber = sts_stub(signed=True)
    expect_caller(sts_stubber, SSO_ARN)
    s3, s3_stubber = s3_stub()
    _expect_put(s3_stubber, "cuh-test-pages", f"claude/{FIXED_ID}.html", page.read_bytes())
    with sts_stubber, s3_stubber:
        result = publish(page, sso, sso_loader=lambda profile, region: CREDS, sts_client=sts,
                         s3_client_factory=lambda r, c: s3, object_id=FIXED_ID)
    assert result.url == f"https://pages.example.nhs.uk/claude/{FIXED_ID}.html"
    assert (result.bucket, result.key, result.size) == ("cuh-test-pages",
                                                        f"claude/{FIXED_ID}.html", 2048)


def test_sso_golden_admin_refused_without_upload(html, sso):
    sts, sts_stubber = sts_stub(signed=True)
    expect_caller(sts_stubber, ADMIN_ARN)

    def factory(region, credentials):
        raise AssertionError("S3 client must not be created")

    with sts_stubber, pytest.raises(IdentityMismatch, match="AdministratorAccess"):
        publish(html, sso, sso_loader=lambda p, r: CREDS, sts_client=sts,
                s3_client_factory=factory, object_id=FIXED_ID)


def test_sso_refuses_a_token(html, sso):
    with pytest.raises(InputError, match="SSO profile"):
        publish(html, sso, token=TOKEN, sso_loader=lambda p, r: CREDS)


def test_sso_loader_gets_profile_and_region(html, sso):
    seen = {}

    def loader(profile, region):
        seen.update(profile=profile, region=region)
        raise CredentialError("SSO login needed")

    with pytest.raises(CredentialError):
        publish(html, sso, sso_loader=loader)
    assert seen == {"profile": "claude-code-publish", "region": "eu-west-2"}
    assert STS_CREDENTIALS["SessionToken"] == "session"
