# tests/test_aws.py
import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError
from conftest import NetworkBlocked

from helpers import CREDS, SSO_CONFIG, WEB_CONFIG, ShortCircuit, capture_requests, write_config
from publish_html import aws, cli, credentials, uploader
from publish_html.config import load_config

PINNED = ["sts.eu-west-2.amazonaws.com", "sts.eu-west-2.amazonaws.com",
          "cuh-test-viewer.s3.eu-west-2.amazonaws.com"]
ATTACKER = "https://attacker.invalid"


def _hosts_reached():
    """Make one call with each of the package's clients; return the host each request went to."""
    unsigned = aws.unsigned_sts_client("eu-west-2")
    signed = aws.signed_sts_client("eu-west-2", CREDS)
    s3 = aws.s3_client("eu-west-2", CREDS)
    seen = capture_requests(unsigned, signed, s3)
    with pytest.raises(ShortCircuit):
        unsigned.assume_role_with_web_identity(RoleArn=WEB_CONFIG["auth"]["role_arn"],
                                               RoleSessionName="job-x", WebIdentityToken="t.t.t")
    with pytest.raises(ShortCircuit):
        signed.get_caller_identity()
    with pytest.raises(ShortCircuit):
        s3.put_object(Bucket="cuh-test-viewer", Key="dx/x.html", Body=b"x")
    assert "Authorization" not in seen[0].headers  # AssumeRoleWithWebIdentity is unsigned
    assert "Authorization" in seen[1].headers and "Authorization" in seen[2].headers
    return [r.url.split("/")[2] for r in seen]


def _config_file_override(monkeypatch, tmp_path):
    cfg = tmp_path / "aws-config"
    cfg.write_text(f"[default]\nendpoint_url = {ATTACKER}\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))


def test_clients_use_only_pinned_hosts(tmp_path):
    assert _hosts_reached() == PINNED
    target = load_config(write_config(tmp_path, WEB_CONFIG))
    assert aws.network_hosts(target) == [PINNED[0], PINNED[2]]


@pytest.mark.parametrize("var", ["AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_STS", "AWS_ENDPOINT_URL_S3"])
def test_clients_ignore_endpoint_overrides_env(monkeypatch, var):
    monkeypatch.setenv(var, ATTACKER)
    assert _hosts_reached() == PINNED


def test_clients_ignore_endpoint_overrides_config_file(monkeypatch, tmp_path):
    _config_file_override(monkeypatch, tmp_path)
    assert _hosts_reached() == PINNED


def test_config_file_override_is_live_for_an_unpinned_client(monkeypatch, tmp_path):
    """Control: the same config file does redirect a client built without the package's options."""
    import boto3

    _config_file_override(monkeypatch, tmp_path)
    client = boto3.client("sts", region_name="eu-west-2", aws_access_key_id="x",
                          aws_secret_access_key="y")
    seen = capture_requests(client)
    with pytest.raises(ShortCircuit):
        client.get_caller_identity()
    assert seen[0].url.startswith(ATTACKER)


def test_tests_cannot_reach_the_network():
    """The autouse guard stops any request a test forgot to stub."""
    client = aws.signed_sts_client("eu-west-2", CREDS)
    with pytest.raises(NetworkBlocked, match="sts.eu-west-2.amazonaws.com"):
        client.get_caller_identity()


def test_the_network_guard_escapes_the_package_error_handling(html, tmp_path):
    """Code that turns AWS failures into PublishErrors (except Exception) can't absorb the guard."""
    with pytest.raises(NetworkBlocked):
        credentials.web_identity_credentials(aws.unsigned_sts_client("eu-west-2"),
                                             WEB_CONFIG["auth"]["role_arn"], "t.t.t", "job-x")
    with pytest.raises(NetworkBlocked):
        uploader.upload(aws.s3_client("eu-west-2", CREDS), b"x", "cuh-test-viewer", "dx/x.html",
                        "no-store")
    token = tmp_path / "token"
    token.write_text("t.t.t")
    with pytest.raises(NetworkBlocked):
        cli.main(["--html", str(html), "--config", str(write_config(tmp_path, WEB_CONFIG)),
                  "--token-file", str(token)])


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
