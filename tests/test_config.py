# tests/test_config.py
from pathlib import Path

import pytest

from helpers import SSO_CONFIG, WEB_CONFIG, write_config
from publish_html.config import load_config
from publish_html.errors import ConfigError
from publish_html.models import SsoProfileAuth, Target, WebIdentityAuth

TARGETS = Path(__file__).resolve().parents[1] / "targets"


def _target_from(config):
    """The Target a config dict should load to: every field, as in the ported full-config check."""
    auth = dict(config["auth"])
    method = auth.pop("method")
    auth_cls = WebIdentityAuth if method == "web_identity" else SsoProfileAuth
    return Target(auth=auth_cls(**auth), **{k: v for k, v in config.items() if k != "auth"})


def test_web_identity_config(tmp_path):
    assert load_config(write_config(tmp_path, WEB_CONFIG)) == _target_from(WEB_CONFIG)


def test_sso_config(tmp_path):
    assert load_config(write_config(tmp_path, SSO_CONFIG)) == _target_from(SSO_CONFIG)


def test_shipped_dnanexus_target():
    assert load_config(TARGETS / "dnanexus.json") == Target(
        auth=WebIdentityAuth(role_arn="arn:aws:iam::380277572095:role/eggd-publish-html",
                             audience="eggd-publish-html"),
        region="eu-west-2", bucket="cancer-igv", prefix="igv", domain="east.genomics-resources.uk",
        cache_control="no-store", include_filename_in_url=False, max_bytes=209715200)


def test_shipped_claude_code_target():
    assert load_config(TARGETS / "claude-code.json") == Target(
        auth=SsoProfileAuth(profile="claude-code-publish", account_id="380277572095",
                            permission_set="claude-code-publish"),
        region="eu-west-2", bucket="binfx-claude-pages", prefix="claude",
        domain="pages.east.genomics-resources.uk", cache_control="no-store",
        include_filename_in_url=False, max_bytes=20971520)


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
