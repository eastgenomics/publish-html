# tests/conftest.py
import os

import pytest


@pytest.fixture(autouse=True)
def no_ambient_aws(monkeypatch, tmp_path):
    """Tests must not depend on (or leak into) the developer's AWS environment."""
    for var in [v for v in os.environ if v.startswith("AWS_")]:
        monkeypatch.delenv(var)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-aws-credentials"))
    monkeypatch.setenv("HOME", str(tmp_path))  # keeps ~/.aws/sso/cache out of reach


@pytest.fixture
def html(tmp_path):
    path = tmp_path / "145338905-26246S0070.igv.bars.html"
    path.write_text("<!doctype html><html><body>viewer</body></html>")
    return path
