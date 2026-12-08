# tests/test_uploader.py
import pytest

from helpers import CREDS, ShortCircuit, capture_requests, s3_stub
from publish_html.aws import s3_client
from publish_html.errors import OverwriteRefused, UploadError
from publish_html.uploader import upload


def test_upload_sets_headers():
    client, stubber = s3_stub()
    stubber.add_response("put_object", {}, {
        "Bucket": "cuh-test-viewer", "Key": "dx/x.html", "Body": b"<html></html>",
        "ContentType": "text/html; charset=utf-8", "CacheControl": "no-store", "IfNoneMatch": "*"})
    with stubber:
        upload(client, b"<html></html>", "cuh-test-viewer", "dx/x.html", "no-store")
    stubber.assert_no_pending_responses()


@pytest.mark.parametrize("code, status", [("PreconditionFailed", 412),
                                          ("ConditionalRequestConflict", 409)])
def test_upload_refuses_to_overwrite(code, status):
    client, stubber = s3_stub()
    stubber.add_client_error("put_object", code, "pre-condition failed", http_status_code=status)
    with stubber, pytest.raises(OverwriteRefused, match="already exists; refusing to overwrite"):
        upload(client, b"x", "cuh-test-viewer", "dx/x.html", "no-store")


def test_upload_failure_reports_code_only():
    client, stubber = s3_stub()
    stubber.add_client_error("put_object", "AccessDenied", "denied with detail")
    with stubber, pytest.raises(UploadError, match="PutObject .* failed: AccessDenied") as info:
        upload(client, b"x", "cuh-test-viewer", "dx/x.html", "no-store")
    assert "detail" not in str(info.value)


def test_real_client_sends_if_none_match_on_the_wire():
    s3 = s3_client("eu-west-2", CREDS)
    seen = capture_requests(s3)
    with pytest.raises(UploadError):  # ShortCircuit is wrapped by upload()
        upload(s3, b"x", "cuh-test-viewer", "dx/x.html", "no-store")
    headers = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in seen[0].headers.items()}
    assert headers["If-None-Match"] == "*"
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert ShortCircuit  # imported for clarity: the hook raised it
