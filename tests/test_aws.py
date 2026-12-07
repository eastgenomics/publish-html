# tests/test_aws.py
import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError

from helpers import CREDS, SSO_CONFIG, WEB_CONFIG, ShortCircuit, capture_requests, write_config
from publish_html import aws
from publish_html.config import load_config


def test_clients_use_only_pinned_hosts(tmp_path):
    target = load_config(write_config(tmp_path, WEB_CONFIG))
    sts = aws.unsigned_sts_client("eu-west-2")
    s3 = aws.s3_client("eu-west-2", CREDS)
    seen = capture_requests(sts, s3)
    with pytest.raises(ShortCircuit):
        sts.assume_role_with_web_identity(RoleArn=target.auth.role_arn,
                                          RoleSessionName="job-x", WebIdentityToken="t.t.t")
    with pytest.raises(ShortCircuit):
        s3.put_object(Bucket=target.bucket, Key="dx/x.html", Body=b"x")
    hosts = [r.url.split("/")[2] for r in seen]
    assert hosts == aws.network_hosts(target)
    assert "Authorization" not in seen[0].headers  # the STS call is unsigned


def test_clients_ignore_endpoint_overrides(monkeypatch, tmp_path):
    for var in ("AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3", "AWS_ENDPOINT_URL_STS"):
        monkeypatch.setenv(var, "https://attacker.invalid")
    cfg = tmp_path / "aws-config"
    cfg.write_text("[default]\nendpoint_url = https://attacker.invalid\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
    test_clients_use_only_pinned_hosts(tmp_path)
    signed = aws.signed_sts_client("eu-west-2", CREDS)
    seen = capture_requests(signed)
    with pytest.raises(ShortCircuit):
        signed.get_caller_identity()
    assert seen[0].url.split("/")[2] == "sts.eu-west-2.amazonaws.com"
    assert "Authorization" in seen[0].headers


def test_network_hosts_for_sso_target(tmp_path):
    target = load_config(write_config(tmp_path, SSO_CONFIG))
    assert aws.network_hosts(target) == [
        "portal.sso.eu-west-2.amazonaws.com", "oidc.eu-west-2.amazonaws.com",
        "sts.eu-west-2.amazonaws.com", "cuh-test-pages.s3.eu-west-2.amazonaws.com"]


def test_error_code_and_status_never_message():
    err = ClientError({"Error": {"Code": "AccessDenied", "Message": "contains secret"},
                       "ResponseMetadata": {"HTTPStatusCode": 403}}, "PutObject")
    assert aws.aws_error_code(err) == "AccessDenied (HTTP 403)"


def test_error_code_falls_back_to_class_name():
    assert aws.aws_error_code(ConnectTimeoutError(endpoint_url="https://x")) == "ConnectTimeoutError"


def test_client_options_are_bounded_and_fresh():
    for _ in range(2):  # a shared options dict would be rewritten by botocore on first use
        config = aws.s3_client("eu-west-2", CREDS).meta.config
        assert config.retries == {"mode": "standard", "total_max_attempts": 4}
        assert (config.connect_timeout, config.read_timeout) == (10, 60)
    assert aws.client_options()["retries"] == {"max_attempts": 3, "mode": "standard"}
    assert aws.client_options()["ignore_configured_endpoint_urls"] is True
