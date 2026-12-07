# tests/test_config.py
from pathlib import Path

import pytest

from helpers import SSO_CONFIG, WEB_CONFIG, write_config
from publish_html.config import load_config
from publish_html.errors import ConfigError
from publish_html.models import SsoProfileAuth, WebIdentityAuth

TARGETS = Path(__file__).resolve().parents[1] / "targets"


def test_web_identity_config(tmp_path):
    target = load_config(write_config(tmp_path, WEB_CONFIG))
    assert target.auth == WebIdentityAuth(WEB_CONFIG["auth"]["role_arn"], "eggd-publish-html")
    assert (target.bucket, target.prefix, target.max_bytes) == ("cuh-test-viewer", "dx", 209715200)


def test_sso_config(tmp_path):
    target = load_config(write_config(tmp_path, SSO_CONFIG))
    assert target.auth == SsoProfileAuth("claude-code-publish", "380277572095", "claude-code-publish")


def test_shipped_dnanexus_target():
    target = load_config(TARGETS / "dnanexus.json")
    assert isinstance(target.auth, WebIdentityAuth)
    assert (target.bucket, target.prefix, target.domain, target.max_bytes) == (
        "cancer-igv", "igv", "east.genomics-resources.uk", 209715200)
    assert target.cache_control == "no-store" and target.include_filename_in_url is False


def test_shipped_claude_code_target():
    target = load_config(TARGETS / "claude-code.json")
    assert target.auth == SsoProfileAuth("claude-code-publish", "380277572095", "claude-code-publish")
    assert (target.bucket, target.prefix, target.domain, target.max_bytes) == (
        "binfx-claude-pages", "claude", "pages.east.genomics-resources.uk", 20971520)
    assert target.cache_control == "no-store" and target.include_filename_in_url is False


@pytest.mark.parametrize("overrides, message", [
    ({"region": "Europe"}, "region"),
    ({"bucket": "my.dotted.bucket"}, "bucket"),
    ({"bucket": "Upper"}, "bucket"),
    ({"prefix": "/dx/"}, "prefix"),
    ({"prefix": "dx/../x y"}, "prefix"),
    ({"domain": "https://viewer.example.nhs.uk"}, "domain"),
    ({"include_filename_in_url": "false"}, "must be bool"),
    ({"cache_control": 86400}, "must be str"),
    ({"max_bytes": True}, "must be int"),
    ({"max_bytes": 0}, "max_bytes"),
    ({"max_bytes": 209715201}, "max_bytes"),
    ({"extra": 1}, "unknown keys"),
    ({"bucket": "TODO"}, "placeholder"),
])
def test_rejects_top_level(tmp_path, overrides, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write_config(tmp_path, WEB_CONFIG, **overrides))


@pytest.mark.parametrize("base, auth, message", [
    (WEB_CONFIG, {"method": "password"}, "auth.method"),
    (WEB_CONFIG, {"role_arn": "arn:aws:iam::12:role/x"}, "role_arn"),
    (WEB_CONFIG, {"role_arn": "TODO"}, "placeholder"),
    (WEB_CONFIG, {"audience": "  "}, "audience"),
    (WEB_CONFIG, {"profile": "x"}, "unknown keys"),
    (SSO_CONFIG, {"account_id": "12"}, "account_id"),
    (SSO_CONFIG, {"permission_set": "has space"}, "permission_set"),
    (SSO_CONFIG, {"permission_set": "x" * 33}, "permission_set"),
    (SSO_CONFIG, {"profile": "a b"}, "profile"),
    (SSO_CONFIG, {"account_id": 380277572095}, "must be str"),
])
def test_rejects_auth(tmp_path, base, auth, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write_config(tmp_path, base, auth=auth))


def test_missing_key(tmp_path):
    with pytest.raises(ConfigError, match="missing keys: bucket"):
        load_config(write_config(tmp_path, WEB_CONFIG, drop=("bucket",)))


def test_missing_auth_key(tmp_path):
    path = write_config(tmp_path, SSO_CONFIG,
                        auth={"method": "sso_profile", "profile": "p", "account_id": "380277572095"})
    path.write_text(path.read_text().replace(', "permission_set": "claude-code-publish"', ""))
    with pytest.raises(ConfigError, match="missing keys: auth.permission_set"):
        load_config(path)


def test_not_json(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json")
    with pytest.raises(ConfigError, match="cannot read config"):
        load_config(path)


def test_not_an_object(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("[]")
    with pytest.raises(ConfigError, match="JSON object"):
        load_config(path)
