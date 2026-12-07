# publish-html — implementation plan

## 0. Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Python | 3.10+ (3.12 matches the DNAnexus Ubuntu 24.04 worker) | Package and tests |
| uv | 0.4+ | venvs, `uv build`, `uv pip compile --generate-hashes` |
| Terraform | 1.10+ (native S3 locking; `mock_provider` needs 1.7+) | PR3 |
| checkov | pinned in `ci/requirements-checkov.txt` | PR3/PR4 |
| AWS CLI v2 | 2.22+ | Manual login and checks only; the package uses boto3 |
| gh | any | PRs and releases |
| dx-toolkit | current | PR5 app build and test job (human) |

Access: read access to `eastgenomics/eggd_publish_html` (branch `DI-4174_aws_config_terraform`)
to port the code and tests. No AWS access is needed for PR1, PR2 or PR4. PR3's plan and apply,
PR5's test job and PR6's pilot are done by a human with AWS or DNAnexus access.

## 1. Project scaffold

The target file tree is in README.md, "Project layout". Create the repo with `specification/`
as its first commit on `main` (this directory set). Everything else arrives through PR1–PR4.

### 1.1 `pyproject.toml` (PR1)

```toml
[build-system]
requires = ["hatchling>=1.25"]
build-backend = "hatchling.build"

[project]
name = "publish-html"
version = "0.1.0"
description = "Publish one HTML file to the hospital-network-only site, from Claude Code or DNAnexus jobs"
readme = "README.md"
requires-python = ">=3.10"
license = { text = "MIT" }
# PutObject IfNoneMatch needs a 2024+ botocore; stay below 2 so the app's vendored 1.43.x satisfies it.
dependencies = ["boto3>=1.36,<2"]

[project.optional-dependencies]
dev = ["pytest>=8", "pytest-cov>=5", "ruff>=0.6", "bandit>=1.7", "pip-audit>=2.7"]

[project.scripts]
publish-html = "publish_html.cli:entry"

[tool.hatch.build.targets.wheel]
packages = ["src/publish_html"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q --strict-markers"

[tool.coverage.run]
source = ["publish_html"]
branch = true

[tool.coverage.report]
fail_under = 95
show_missing = true

[tool.ruff]
line-length = 110
target-version = "py310"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "S", "BLE", "UP"]

[tool.ruff.lint.isort]
known-first-party = ["publish_html", "helpers"]

[tool.ruff.lint.per-file-ignores]
"tests/*" = ["S101", "S105", "S106", "S107"]
```

### 1.2 Target configs (PR1)

`targets/dnanexus.json` and `targets/claude-code.json`. Full content is in REFERENCE.md §2.2.

### 1.3 `.gitignore` (PR1)

```
__pycache__/
*.egg-info/
.venv/
dist/
.coverage
htmlcov/
.terraform/
*.tfvars
!*.tfvars.example
*.tfplan
```

## 2. Build and review plan

### 2.1 How test-first development fits the requested PR order

The reviewers asked for one kind of change per PR: **code, then tests, then Terraform, then CI**.
Development still follows Red/Green TDD:

1. All work happens on one working branch, `dev`. For each milestone, write the tests, run them
   and see them fail (Red), then write the code until they pass (Green). Commit tests and code
   as **separate commits** (`test(Mn): …`, `feat(Mn): …`) so the history shows the order.
2. When M1–M11 are green on `dev`, cut four stacked branches from it **by path** (§2.3). Each PR
   contains only its own paths, and the stack ends byte-identical to `dev`.
3. PR1's body states that the tests are in PR2, and includes the PR2-branch test and coverage
   output, so reviewers of the code can see the evidence.
4. Merge order: PR1 → PR2 → PR3 → PR4. Don't merge PR1 into `main` until PR2 is approved. As with
   earlier stacks in this org, the approved PR2 can be merged into PR1's branch first.

PR5 (`eggd_publish_html`) and PR6 (`eastgen-plugin`) are separate repositories. They follow after
the `v0.1.0` tag, which PR4's release workflow builds.

### 2.2 Milestones

| M | Module(s) | Red tests written | Green when | PR |
|---|---|---|---|---|
| M1 | `errors.py`, `models.py`, `__init__.py` | `test_models.py` | `pytest tests/test_models.py` green | PR1 + PR2 |
| M2 | `config.py`, `targets/*.json` | `test_config.py` | `pytest tests/test_config.py` green | PR1 + PR2 |
| M3 | `keys.py`, `redact.py` (ported) | `test_keys_redact.py` (ported) | `pytest tests/test_keys_redact.py` green | PR1 + PR2 |
| M4 | `aws.py` | `test_aws.py` (partly ported) | `pytest tests/test_aws.py` green | PR1 + PR2 |
| M5 | `credentials.py`, DNAnexus half | `test_credentials.py::web` (ported) | `pytest tests/test_credentials.py -k web` green | PR1 + PR2 |
| M6 | `credentials.py`, Claude Code half | `test_credentials.py::sso` | `pytest tests/test_credentials.py` green | PR1 + PR2 |
| M7 | `uploader.py` (ported) | `test_uploader.py` (ported) | `pytest tests/test_uploader.py` green | PR1 + PR2 |
| M8 | `publisher.py` | `test_publisher.py` (ported + golden) | `pytest tests/test_publisher.py` green | PR1 + PR2 |
| M9 | `cli.py`, README, CHANGELOG | `test_cli.py` (ported + new) | `pytest --cov --cov-fail-under=95` green, ruff and bandit clean | PR1 + PR2 |
| M10 | `infra/terraform`, `infra/identity-center`, `docs/operations.md` | `tests/*.tftest.hcl` | `terraform validate` and `terraform test` green; checkov clean | PR3 |
| M11 | `.github/workflows/*`, `ci/*` | the workflows themselves | all workflows green on the PR | PR4 |
| M12 | `eggd_publish_html` wrapper | app repo tests updated | app pytest green; DNAnexus test job outputs a URL (human) | PR5 |
| M13 | `eastgen-plugin` skill `publish-page` | skill lint, pilot checklist | pilot checklist complete (human) | PR6 |

The shared test helpers (`tests/conftest.py`, `tests/helpers.py`) are written at the start of M1
and grow with each milestone.

```python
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
```

```python
# tests/helpers.py
"""Shared constants and stub helpers. No network: every boto3 client is stubbed or short-circuited."""

import copy
import datetime
import json
import uuid

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.stub import Stubber

from publish_html.models import Credentials

FIXED_ID = uuid.UUID("12345678-1234-4234-8234-123456789abc")
TOKEN = "header.payload.signature"  # dummy JWT-shaped value
ACCOUNT = "380277572095"
ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/eggd-publish-html"
SSO_ARN = (f"arn:aws:sts::{ACCOUNT}:assumed-role/"
           "AWSReservedSSO_claude-code-publish_0a1b2c3d4e5f6789/user@example.org")
ADMIN_ARN = (f"arn:aws:sts::{ACCOUNT}:assumed-role/"
             "AWSReservedSSO_AdministratorAccess_0123456789abcdef/user@example.org")

STS_CREDENTIALS = {
    "AccessKeyId": "ASIAEXAMPLEEXAMPLE00",
    "SecretAccessKey": "secret",
    "SessionToken": "session",
    "Expiration": datetime.datetime(2026, 12, 7, 12, 15, tzinfo=datetime.timezone.utc),
}
CREDS = Credentials("ASIAEXAMPLEEXAMPLE00", "secret", "session")

WEB_CONFIG = {
    "auth": {"method": "web_identity", "role_arn": ROLE_ARN, "audience": "eggd-publish-html"},
    "region": "eu-west-2",
    "bucket": "cuh-test-viewer",
    "prefix": "dx",
    "domain": "viewer.example.nhs.uk",
    "cache_control": "no-store",
    "include_filename_in_url": False,
    "max_bytes": 209715200,
}

SSO_CONFIG = {
    "auth": {"method": "sso_profile", "profile": "claude-code-publish",
             "account_id": ACCOUNT, "permission_set": "claude-code-publish"},
    "region": "eu-west-2",
    "bucket": "cuh-test-pages",
    "prefix": "claude",
    "domain": "pages.example.nhs.uk",
    "cache_control": "no-store",
    "include_filename_in_url": False,
    "max_bytes": 20971520,
}


class ShortCircuit(Exception):
    """Raised from a before-send hook so no request leaves the machine."""


def write_config(tmp_path, base, *, auth=None, drop=(), **overrides):
    config = copy.deepcopy(base)
    config.update(overrides)
    if auth is not None:
        config["auth"] = {**config["auth"], **auth}
    for key in drop:
        config.pop(key)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    return path


def sts_stub(signed=False):
    if signed:
        client = boto3.client("sts", region_name="eu-west-2",
                              aws_access_key_id="x", aws_secret_access_key="y")
    else:
        client = boto3.client("sts", region_name="eu-west-2",
                              config=Config(signature_version=UNSIGNED))
    return client, Stubber(client)


def s3_stub():
    client = boto3.client("s3", region_name="eu-west-2",
                          aws_access_key_id="x", aws_secret_access_key="y")
    return client, Stubber(client)


def expect_assume_role(stubber, job_id="job-ABC123", token=TOKEN):
    stubber.add_response(
        "assume_role_with_web_identity",
        {"Credentials": STS_CREDENTIALS},
        {"RoleArn": ROLE_ARN, "RoleSessionName": job_id,
         "WebIdentityToken": token, "DurationSeconds": 900},
    )


def expect_caller(stubber, arn=SSO_ARN):
    stubber.add_response(
        "get_caller_identity",
        {"UserId": "AROAEXAMPLE:user", "Account": arn.split(":")[4], "Arn": arn},
        {},
    )


def capture_requests(*clients):
    """Register a before-send hook on each client; return the list it fills."""
    seen = []

    def capture(request, **_):
        seen.append(request)
        raise ShortCircuit()

    for client in clients:
        client.meta.events.register("before-send", capture)
    return seen
```

### 2.3 Cutting the PRs from `dev`

Run when M1–M11 are green on `dev`. Each `gh`/`git push` is its own plain call (team sandbox rule).

```bash
git fetch origin
git switch -c pr1-code --no-track origin/main
git checkout dev -- pyproject.toml README.md CHANGELOG.md .gitignore src targets
git commit -m "feat: publish-html library and CLI for Claude Code and DNAnexus publishers"

git switch -c pr2-tests
git checkout dev -- tests
git commit -m "test: unit tests for publish-html, including every test ported from eggd_publish_html"

git switch -c pr3-infra
git checkout dev -- infra docs/operations.md
git commit -m "feat(infra): shared site module, Claude Code site, DNAnexus app allow-list, Identity Center permission set"

git switch -c pr4-ci
git checkout dev -- .github ci
git commit -m "ci: tests, Terraform checks and release workflow"

git diff --stat dev pr4-ci          # must print nothing: the stack equals dev
```

Then push each branch and open the PRs with `--base main`, `--base pr1-code`,
`--base pr2-tests` and `--base pr3-infra` respectively, each body linking the Jira issue.

---

## 3. Milestone 1 — errors, models, package (TDD)

### Red: write tests first

```python
# tests/test_models.py
import dataclasses

import pytest

from publish_html import __version__
from publish_html.errors import (ConfigError, CredentialError, IdentityMismatch, InputError,
                                 OverwriteRefused, PublishError, UploadError)
from publish_html.models import Credentials, PublishResult


def test_version():
    assert __version__ == "0.1.0"


@pytest.mark.parametrize("cls", [ConfigError, InputError, CredentialError, UploadError])
def test_errors_are_publish_errors(cls):
    assert issubclass(cls, PublishError)


def test_specific_errors():
    assert issubclass(IdentityMismatch, CredentialError)
    assert issubclass(OverwriteRefused, UploadError)


def test_credentials_never_print_their_values():
    creds = Credentials("ASIAEXAMPLE", "s3cr3t", "t0ken")
    for text in (repr(creds), str(creds), f"{creds}"):
        assert "s3cr3t" not in text and "t0ken" not in text and "ASIAEXAMPLE" not in text


def test_models_are_frozen():
    result = PublishResult("u", "b", "k", 1, "0" * 64)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.url = "x"
```

Expected failure: `ModuleNotFoundError: No module named 'publish_html'`.

### Green: implement

```python
# src/publish_html/__init__.py
"""Publish one HTML file to the hospital-network-only site."""

__version__ = "0.1.0"
```

```python
# src/publish_html/errors.py
"""Every failure the CLI reports is a PublishError. Messages never contain AWS error messages."""


class PublishError(Exception):
    """Any failure that must stop the publish."""


class ConfigError(PublishError):
    """The target config is unreadable or invalid."""


class InputError(PublishError):
    """The HTML file, token or command-line inputs are unusable."""


class CredentialError(PublishError):
    """AWS credentials could not be obtained."""


class IdentityMismatch(CredentialError):
    """Credentials were obtained but are not the identity this target requires."""


class UploadError(PublishError):
    """PutObject failed."""


class OverwriteRefused(UploadError):
    """The key already exists; create-only refused to replace it."""
```

```python
# src/publish_html/models.py
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WebIdentityAuth:
    role_arn: str
    audience: str


@dataclass(frozen=True)
class SsoProfileAuth:
    profile: str
    account_id: str
    permission_set: str


Auth = WebIdentityAuth | SsoProfileAuth


@dataclass(frozen=True)
class Target:
    auth: Auth
    region: str
    bucket: str
    prefix: str
    domain: str
    cache_control: str
    include_filename_in_url: bool
    max_bytes: int


@dataclass(frozen=True, repr=False)
class Credentials:
    access_key_id: str
    secret_access_key: str
    session_token: str

    def __repr__(self) -> str:
        return "Credentials(<redacted>)"


@dataclass(frozen=True)
class PublishResult:
    url: str
    bucket: str
    key: str
    size: int
    sha256: str
```

**Verification:** `uv run pytest tests/test_models.py`, all tests green.

---

## 4. Milestone 2 — config (TDD)

### Red: write tests first

```python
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
```

Expected failure: `ModuleNotFoundError: No module named 'publish_html.config'`.

### Green: implement `config.py`

```python
# src/publish_html/config.py
"""Strict target-config loading. No network, no AWS config files."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .errors import ConfigError
from .models import SsoProfileAuth, Target, WebIdentityAuth

ROLE_ARN_RE = re.compile(r"^arn:aws:iam::\d{12}:role/[\w+=,.@/-]{1,512}$")
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")  # no dots: they break virtual-host TLS
PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
ACCOUNT_RE = re.compile(r"^\d{12}$")
PERMISSION_SET_RE = re.compile(r"^[\w+=,.@-]{1,32}$")
PROFILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_BYTES_LIMIT = 200 * 1024 * 1024

TOP_LEVEL = {
    "auth": dict, "region": str, "bucket": str, "prefix": str, "domain": str,
    "cache_control": str, "include_filename_in_url": bool, "max_bytes": int,
}
AUTH_SCHEMAS = {
    "web_identity": {"method": str, "role_arn": str, "audience": str},
    "sso_profile": {"method": str, "profile": str, "account_id": str, "permission_set": str},
}
TOP_CHECKS = {"region": REGION_RE, "bucket": BUCKET_RE, "prefix": PREFIX_RE, "domain": DOMAIN_RE}
AUTH_CHECKS = {
    "web_identity": {"role_arn": ROLE_ARN_RE},
    "sso_profile": {"profile": PROFILE_RE, "account_id": ACCOUNT_RE,
                    "permission_set": PERMISSION_SET_RE},
}


def _check_shape(obj: dict, schema: dict, where: str) -> None:
    missing = sorted(set(schema) - set(obj))
    if missing:
        raise ConfigError(f"config is missing keys: {', '.join(where + k for k in missing)}")
    unknown = sorted(set(obj) - set(schema))
    if unknown:
        raise ConfigError(f"config has unknown keys: {', '.join(where + k for k in unknown)}")
    for key, expected in schema.items():
        if type(obj[key]) is not expected:  # exact: a bool is not an int
            raise ConfigError(f"config key {where}{key} must be {expected.__name__}")
    placeholders = sorted(where + k for k, v in obj.items() if v == "TODO")
    if placeholders:
        raise ConfigError(f"config still has placeholder values: {', '.join(placeholders)}")


def _check_patterns(obj: dict, checks: dict, where: str) -> None:
    for key, pattern in checks.items():
        if not pattern.match(obj[key]):
            raise ConfigError(f"config key {where}{key} is not valid: {obj[key]!r}")


def load_config(path: str | Path) -> Target:
    """Read and validate a target config. Raises ConfigError on any problem."""
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as err:
        raise ConfigError(f"cannot read config {path}: {err}") from err
    if not isinstance(raw, dict):
        raise ConfigError("config must be a JSON object")

    _check_shape(raw, TOP_LEVEL, "")
    _check_patterns(raw, TOP_CHECKS, "")
    if not 1 <= raw["max_bytes"] <= MAX_BYTES_LIMIT:
        raise ConfigError(f"config key max_bytes must be between 1 and {MAX_BYTES_LIMIT}")

    auth_raw = raw["auth"]
    method = auth_raw.get("method")
    if method not in AUTH_SCHEMAS:
        raise ConfigError(f"config key auth.method must be one of: {', '.join(AUTH_SCHEMAS)}")
    _check_shape(auth_raw, AUTH_SCHEMAS[method], "auth.")
    _check_patterns(auth_raw, AUTH_CHECKS[method], "auth.")

    if method == "web_identity":
        if not auth_raw["audience"].strip():
            raise ConfigError("config key auth.audience is empty")
        auth = WebIdentityAuth(role_arn=auth_raw["role_arn"], audience=auth_raw["audience"])
    else:
        auth = SsoProfileAuth(profile=auth_raw["profile"], account_id=auth_raw["account_id"],
                              permission_set=auth_raw["permission_set"])

    return Target(auth=auth, **{k: raw[k] for k in TOP_LEVEL if k != "auth"})
```

Write `targets/dnanexus.json` and `targets/claude-code.json` from REFERENCE.md §2.2.

**Verification:** `uv run pytest tests/test_config.py`, all tests green.

---

## 5. Milestone 3 — keys and redaction (ported, TDD)

### Red: write tests first

Port these tests from `eggd_publish_html/tests/test_publish_html.py` unchanged, apart from the
imports and `InputError` in place of `PublishError`: `test_key_uuid_only_by_default`,
`test_key_with_filename`, `test_key_rejects_non_uuid`, `test_safe_filename`,
`test_safe_filename_rejects`, `test_build_url_quotes`, `test_redact`.

```python
# tests/test_keys_redact.py
import pytest

from helpers import FIXED_ID
from publish_html.errors import InputError
from publish_html.keys import build_key, build_url, safe_filename
from publish_html.redact import redact


def test_key_uuid_only_by_default():
    assert build_key("dx", "s1.igv.bars.html", FIXED_ID, False) == f"dx/{FIXED_ID}.html"


def test_key_with_filename():
    assert build_key("a/b", "s1.igv.bars.html", FIXED_ID, True) == f"a/b/{FIXED_ID}/s1.igv.bars.html"


def test_key_rejects_non_uuid():
    with pytest.raises(ValueError):
        build_key("dx", "s1.html", "../../etc", False)


@pytest.mark.parametrize("name, expected", [
    ("145338905-26246S0070-26TSOD118-8471-M.igv.bars.html",
     "145338905-26246S0070-26TSOD118-8471-M.igv.bars.html"),
    ("/home/dnanexus/in/html_file/s 1.HTML", "s_1.HTML"),
    ("..hidden.html", "hidden.html"),
    ("a<script>.html", "a_script_.html"),
])
def test_safe_filename(name, expected):
    assert safe_filename(name) == expected


@pytest.mark.parametrize("name", ["report.pdf", ".html", "html", "x.html.gz"])
def test_safe_filename_rejects(name):
    with pytest.raises(InputError):
        safe_filename(name)


def test_build_url_quotes():
    assert build_url("d.example.org", "dx/a b.html") == "https://d.example.org/dx/a%20b.html"


@pytest.mark.parametrize("text, secret, expected", [
    ("plain message", None, "plain message"),
    ("tok=abc.def", "abc.def", "tok=<redacted-token>"),
    ("x eyJhbGciOi.eyJzdWIiOi.sig y", None, "x <redacted-token> y"),
    ("x eyJhbGciOi.eyJzdWIiOi y", None, "x <redacted-token> y"),
    ("x eyAiYWxnIjogIlJTMjU2In0.eyAic3ViIjogIngifQ.c2lnbmF0dXJl y", None, "x <redacted-token> y"),
    ("x eyAiYWxnIjogIlJTMjU2In0.eyAic3ViIjogIngifQ y", None, "x <redacted-token> y"),
    ("cut eyJhbGciOiJSUzI1", None, "cut <redacted-token>"),
    ("monkeyabcdefghijklmnop", None, "monkeyabcdefghijklmnop"),
    ("cancer-igv.s3.eu-west-2.amazonaws.com", None, "cancer-igv.s3.eu-west-2.amazonaws.com"),
    ("igv/d71320d2-e52f-431d-b6ef-6b1e72bab48a.html", None,
     "igv/d71320d2-e52f-431d-b6ef-6b1e72bab48a.html"),
])
def test_redact(text, secret, expected):
    assert redact(text, secret) == expected
```

### Green: implement

Copy `safe_filename`, `build_key`, `build_url`, `UNSAFE_FILENAME_RE`, `JWT_RE` and `redact` from
`eggd_publish_html/resources/home/dnanexus/publish_html/publish_html.py` into the two modules.
Change only: `safe_filename` raises `InputError`.

```python
# src/publish_html/keys.py
import re
import uuid
from pathlib import Path
from urllib.parse import quote

from .errors import InputError

UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def safe_filename(name: str) -> str:
    """Base name with anything outside [A-Za-z0-9._-] replaced; must end in .html."""
    base = UNSAFE_FILENAME_RE.sub("_", Path(name).name).lstrip(".")
    if len(base) <= len(".html") or not base.lower().endswith(".html"):
        raise InputError(f"input file name must end in .html: {name!r}")
    return base


def build_key(prefix: str, filename: str, object_id, include_filename: bool) -> str:
    """S3 key: <prefix>/<uuid>.html, or <prefix>/<uuid>/<safe filename>."""
    object_id = str(uuid.UUID(str(object_id)))  # rejects anything that is not a UUID
    if include_filename:
        return f"{prefix}/{object_id}/{safe_filename(filename)}"
    return f"{prefix}/{object_id}.html"


def build_url(domain: str, key: str) -> str:
    return f"https://{domain}/{quote(key, safe='/')}"
```

```python
# src/publish_html/redact.py
import re

# Copied verbatim from eggd_publish_html (see its comment for the reasoning behind each branch).
JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])ey[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)*"
    r"|(?<![A-Za-z0-9_-])ey[A-Za-z0-9_-]{10,}"
    r"|(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
)


def redact(text, secret: str | None = None) -> str:
    """Remove the token (and anything JWT-shaped) from a message before it is printed."""
    text = str(text)
    if secret and secret.strip():
        text = text.replace(secret.strip(), "<redacted-token>")
    return JWT_RE.sub("<redacted-token>", text)
```

**Verification:** `uv run pytest tests/test_keys_redact.py`, all tests green.

---

## 6. Milestone 4 — pinned AWS clients (TDD)

### Red: write tests first

```python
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
```

### Green: implement `aws.py`

```python
# src/publish_html/aws.py
"""Every boto3 client the package uses. Explicit regional endpoints; configured overrides ignored."""

from __future__ import annotations

from .models import Credentials, SsoProfileAuth, Target



def client_options() -> dict:
    """Fresh options for every client: botocore rewrites the retries dict it is given
    (max_attempts 3 -> total_max_attempts 4), so a shared module-level dict must not be used."""
    return dict(
        connect_timeout=10, read_timeout=60,
        retries={"max_attempts": 3, "mode": "standard"},
        ignore_configured_endpoint_urls=True,
    )


def _sts_endpoint(region: str) -> str:
    return f"https://sts.{region}.amazonaws.com"


def unsigned_sts_client(region: str):
    """For AssumeRoleWithWebIdentity: the token is the credential, so the call is unsigned."""
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        config=Config(signature_version=UNSIGNED, **client_options()))


def signed_sts_client(region: str, credentials: Credentials):
    """For GetCallerIdentity with credentials already obtained."""
    import boto3
    from botocore.config import Config

    return boto3.client("sts", region_name=region, endpoint_url=_sts_endpoint(region),
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(**client_options()))


def s3_client(region: str, credentials: Credentials):
    import boto3
    from botocore.config import Config

    return boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                        aws_access_key_id=credentials.access_key_id,
                        aws_secret_access_key=credentials.secret_access_key,
                        aws_session_token=credentials.session_token,
                        config=Config(s3={"addressing_style": "virtual"}, **client_options()))


def aws_error_code(err: BaseException) -> str:
    """Service error code and HTTP status, or the exception class. Never the message."""
    response = getattr(err, "response", None) or {}
    code = response.get("Error", {}).get("Code")
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    if code:
        return f"{code} (HTTP {status})" if status else code
    return type(err).__name__


def network_hosts(target: Target) -> list[str]:
    """Hosts this target's calls reach (for dxapp.json access.network and sandbox allow-lists)."""
    region = target.region
    hosts = [f"sts.{region}.amazonaws.com", f"{target.bucket}.s3.{region}.amazonaws.com"]
    if isinstance(target.auth, SsoProfileAuth):
        hosts = [f"portal.sso.{region}.amazonaws.com", f"oidc.{region}.amazonaws.com"] + hosts
    return hosts
```

**Verification:** `uv run pytest tests/test_aws.py`, all tests green.

---

## 7. Milestone 5 — credentials for DNAnexus jobs (ported, TDD)

### Red: write tests first

```python
# tests/test_credentials.py  (first half)
import pytest

from helpers import CREDS, ROLE_ARN, TOKEN, expect_assume_role, sts_stub
from publish_html import credentials as cr
from publish_html.errors import CredentialError
from publish_html.models import Credentials


class TestWeb:
    def test_web_assume_role_success(self):
        client, stubber = sts_stub()
        expect_assume_role(stubber)
        with stubber:
            assert cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-ABC123") == CREDS
        stubber.assert_no_pending_responses()

    def test_web_assume_role_refused(self):
        client, stubber = sts_stub()
        stubber.add_client_error("assume_role_with_web_identity", "AccessDenied", "Not authorized")
        with stubber, pytest.raises(CredentialError, match="AssumeRoleWithWebIdentity failed: AccessDenied"):
            cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-ABC123")

    def test_web_error_message_is_never_included(self):
        client, stubber = sts_stub()
        stubber.add_client_error("assume_role_with_web_identity", "InvalidIdentityToken", f"bad {TOKEN}")
        with stubber, pytest.raises(CredentialError) as info:
            cr.web_identity_credentials(client, ROLE_ARN, TOKEN, "job-x")
        assert TOKEN not in str(info.value) and "bad" not in str(info.value)

    @pytest.mark.parametrize("raw, expected", [
        ("job-J94gP9j4yvZQ91G1QG801XQ6", "job-J94gP9j4yvZQ91G1QG801XQ6"),
        ("", "publish-html"),          # intentional change from "eggd_publish_html"
        ("a b/c", "a_b_c"),
        ("x" * 80, "x" * 64),
    ])
    def test_web_session_name(self, raw, expected):
        assert cr.session_name(raw) == expected

    def test_web_duration_is_900(self):
        assert cr.CREDENTIAL_SECONDS == 900
        assert isinstance(CREDS, Credentials)
```

### Green: implement the DNAnexus half of `credentials.py`

```python
# src/publish_html/credentials.py  (first half)
"""Short-lived credentials: DNAnexus web identity, or an SSO profile checked against its target."""

from __future__ import annotations

import re

from .aws import aws_error_code
from .errors import CredentialError, IdentityMismatch
from .models import Credentials, SsoProfileAuth

CREDENTIAL_SECONDS = 900  # STS minimum; the upload takes seconds
SESSION_NAME_RE = re.compile(r"[^\w+=,.@-]")


def session_name(raw: str) -> str:
    """STS RoleSessionName: 2-64 chars of [\\w+=,.@-]. Normally the DNAnexus job ID."""
    name = SESSION_NAME_RE.sub("_", raw or "")[:64]
    return name if len(name) >= 2 else "publish-html"


def web_identity_credentials(sts_client, role_arn: str, token: str, name: str) -> Credentials:
    """Exchange a DNAnexus job identity token for 15-minute role credentials."""
    try:
        response = sts_client.assume_role_with_web_identity(
            RoleArn=role_arn, RoleSessionName=name, WebIdentityToken=token,
            DurationSeconds=CREDENTIAL_SECONDS,
        )
    except Exception as err:  # noqa: BLE001 - botocore raises several unrelated classes
        raise CredentialError(
            f"sts:AssumeRoleWithWebIdentity failed: {aws_error_code(err)}") from err
    c = response["Credentials"]
    return Credentials(c["AccessKeyId"], c["SecretAccessKey"], c["SessionToken"])
```

**Verification:** `uv run pytest tests/test_credentials.py -k web`, all tests green.

---

## 8. Milestone 6 — credentials for Claude Code (TDD)

### Red: write tests first

Move these imports to the top of the file with the first half's imports (ruff `E402`/`I`).

```python
# tests/test_credentials.py  (second half, appended)
import boto3
from botocore.exceptions import ProfileNotFound, TokenRetrievalError, UnauthorizedSSOTokenError

from helpers import ADMIN_ARN, ACCOUNT, SSO_ARN, expect_caller
from publish_html.errors import IdentityMismatch
from publish_html.models import SsoProfileAuth

AUTH = SsoProfileAuth("claude-code-publish", ACCOUNT, "claude-code-publish")


class _Frozen:
    def __init__(self, token="session"):
        self.access_key, self.secret_key, self.token = "ASIAEXAMPLEEXAMPLE00", "secret", token


class _Resolved:
    def __init__(self, frozen=None, exc=None):
        self._frozen, self._exc = frozen, exc

    def get_frozen_credentials(self):
        if self._exc:
            raise self._exc
        return self._frozen


def _patch_session(monkeypatch, resolved=None, exc=None):
    class _Session:
        def __init__(self, profile_name=None, region_name=None):
            if exc:
                raise exc
            assert profile_name == "claude-code-publish"

        def get_credentials(self):
            return resolved

    monkeypatch.setattr(boto3, "Session", _Session)


class TestSso:
    def test_sso_loads_credentials(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(_Frozen()))
        assert cr.load_sso_credentials("claude-code-publish", "eu-west-2") == CREDS

    def test_sso_profile_missing(self, monkeypatch):
        _patch_session(monkeypatch, exc=ProfileNotFound(profile="claude-code-publish"))
        with pytest.raises(CredentialError, match="profile claude-code-publish not found"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    @pytest.mark.parametrize("exc", [UnauthorizedSSOTokenError(),
                                     TokenRetrievalError(provider="sso", error_msg="expired")])
    def test_sso_login_needed(self, monkeypatch, exc):
        _patch_session(monkeypatch, _Resolved(exc=exc))
        with pytest.raises(CredentialError, match="aws sso login --profile claude-code-publish"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_no_credentials_at_all(self, monkeypatch):
        _patch_session(monkeypatch, None)
        with pytest.raises(CredentialError, match="SSO login needed"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_refuses_long_lived_keys(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(_Frozen(token=None)))
        with pytest.raises(IdentityMismatch, match="long-lived keys"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_other_failure_reports_class_only(self, monkeypatch):
        _patch_session(monkeypatch, _Resolved(exc=RuntimeError("secret detail")))
        with pytest.raises(CredentialError) as info:
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")
        assert "RuntimeError" in str(info.value) and "secret detail" not in str(info.value)

    def test_sso_real_profile_without_login(self, monkeypatch, tmp_path):
        """A real botocore SSO profile with no cached token asks for a login, without network."""
        cfg = tmp_path / "aws-config"
        cfg.write_text(
            "[profile claude-code-publish]\nsso_session = s\nsso_account_id = 380277572095\n"
            "sso_role_name = claude-code-publish\nregion = eu-west-2\n\n"
            "[sso-session s]\nsso_start_url = https://example.awsapps.com/start\n"
            "sso_region = eu-west-2\n")
        monkeypatch.setenv("AWS_CONFIG_FILE", str(cfg))
        with pytest.raises(CredentialError, match="SSO login needed"):
            cr.load_sso_credentials("claude-code-publish", "eu-west-2")

    def test_sso_identity_accepted(self):
        client, stubber = sts_stub(signed=True)
        expect_caller(stubber, SSO_ARN)
        with stubber:
            assert cr.check_sso_identity(client, AUTH) == SSO_ARN

    @pytest.mark.parametrize("arn", [
        ADMIN_ARN,
        SSO_ARN.replace(ACCOUNT, "111122223333"),
        f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_claude-code-publish_x_0a1b2c3d4e5f6789/u",
        f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_claude-code-publish_0A1B/u",
        f"arn:aws:iam::{ACCOUNT}:user/someone",
    ])
    def test_sso_identity_refused(self, arn):
        client, stubber = sts_stub(signed=True)
        expect_caller(stubber, arn)
        with stubber, pytest.raises(IdentityMismatch) as info:
            cr.check_sso_identity(client, AUTH)
        assert "refusing to publish" in str(info.value)
        assert "user@example.org" not in str(info.value)

    def test_sso_identity_sts_failure(self):
        client, stubber = sts_stub(signed=True)
        stubber.add_client_error("get_caller_identity", "ExpiredToken", "expired")
        with stubber, pytest.raises(CredentialError, match="GetCallerIdentity failed: ExpiredToken"):
            cr.check_sso_identity(client, AUTH)
```

If `test_sso_real_profile_without_login` fails because botocore raises a class not in
`LOGIN_NEEDED`, add that class name to `LOGIN_NEEDED` and record it in the commit message. Don't
broaden the mapping to all exceptions.

### Green: implement the Claude Code half of `credentials.py`

```python
# src/publish_html/credentials.py  (second half, appended)
CALLER_ARN_RE = re.compile(r"^arn:aws:sts::(\d{12}):assumed-role/([^/]+)/.+$")
LOGIN_NEEDED = {
    "SSOTokenLoadError", "UnauthorizedSSOTokenError", "TokenRetrievalError",
    "SSOError", "NoCredentialsError", "PendingAuthorizationExpiredError",
}


def _login_needed(profile: str) -> CredentialError:
    return CredentialError(f"SSO login needed: run  aws sso login --profile {profile}")


def load_sso_credentials(profile: str, region: str) -> Credentials:
    """Role credentials for an Identity Center profile. Never writes to ~/.aws."""
    import boto3
    from botocore.exceptions import ProfileNotFound

    try:
        session = boto3.Session(profile_name=profile, region_name=region)
    except ProfileNotFound as err:
        raise CredentialError(f"AWS profile {profile} not found; see REFERENCE.md §4") from err
    try:
        resolved = session.get_credentials()
        frozen = resolved.get_frozen_credentials() if resolved is not None else None
    except Exception as err:  # noqa: BLE001 - botocore's SSO errors share no useful base class
        if type(err).__name__ in LOGIN_NEEDED:
            raise _login_needed(profile) from err
        raise CredentialError(f"loading SSO credentials failed: {aws_error_code(err)}") from err
    if frozen is None:
        raise _login_needed(profile)
    if not frozen.token:
        raise IdentityMismatch(f"profile {profile} gives long-lived keys, not SSO role credentials")
    return Credentials(frozen.access_key, frozen.secret_key, frozen.token)


def check_sso_identity(sts_client, auth: SsoProfileAuth) -> str:
    """Refuse credentials that are not the target's permission set in the target's account."""
    try:
        arn = sts_client.get_caller_identity()["Arn"]
    except Exception as err:  # noqa: BLE001
        raise CredentialError(f"sts:GetCallerIdentity failed: {aws_error_code(err)}") from err
    expected = re.compile(rf"AWSReservedSSO_{re.escape(auth.permission_set)}_[0-9a-f]{{16}}")
    match = CALLER_ARN_RE.fullmatch(arn)
    role = match.group(2) if match else "<not an assumed role>"
    if not match or match.group(1) != auth.account_id or not expected.fullmatch(role):
        raise IdentityMismatch(
            f"refusing to publish: credentials are for role {role}, expected "
            f"AWSReservedSSO_{auth.permission_set}_<16 hex> in account {auth.account_id}")
    return arn
```

**Verification:** `uv run pytest tests/test_credentials.py`, all tests green.

---

## 9. Milestone 7 — create-only upload (ported, TDD)

### Red: write tests first

```python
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
```

### Green: implement `uploader.py`

```python
# src/publish_html/uploader.py
from .aws import aws_error_code
from .errors import OverwriteRefused, UploadError

CONTENT_TYPE = "text/html; charset=utf-8"


def upload(s3_client, body: bytes, bucket: str, key: str, cache_control: str) -> None:
    """PutObject that never replaces an existing object (If-None-Match: *)."""
    try:
        s3_client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=CONTENT_TYPE,
                             CacheControl=cache_control, IfNoneMatch="*")
    except Exception as err:  # noqa: BLE001
        code = (getattr(err, "response", None) or {}).get("Error", {}).get("Code", "")
        if code in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise OverwriteRefused(f"s3://{bucket}/{key} already exists; refusing to overwrite it") from err
        raise UploadError(f"s3:PutObject to s3://{bucket}/{key} failed: {aws_error_code(err)}") from err
```

**Verification:** `uv run pytest tests/test_uploader.py`, all tests green.

---

## 10. Milestone 8 — publish orchestration (TDD)

### Red: write tests first

```python
# tests/test_publisher.py
import dataclasses
import hashlib

import pytest

from helpers import (ADMIN_ARN, CREDS, FIXED_ID, SSO_ARN, SSO_CONFIG, STS_CREDENTIALS, TOKEN,
                     WEB_CONFIG, expect_assume_role, expect_caller, s3_stub, sts_stub, write_config)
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
```

### Green: implement `publisher.py`

```python
# src/publish_html/publisher.py
"""The six-step publish: inputs, name, file, key, credentials, upload."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from .aws import s3_client, signed_sts_client, unsigned_sts_client
from .credentials import (check_sso_identity, load_sso_credentials, session_name,
                          web_identity_credentials)
from .errors import InputError
from .keys import build_key, build_url, safe_filename
from .models import PublishResult, Target, WebIdentityAuth
from .uploader import upload


def publish(html_path, target: Target, *, token: str | None = None, job_id: str = "",
            sts_client=None, s3_client_factory=None, sso_loader=None,
            object_id=None) -> PublishResult:
    """Upload html_path to target and return the result. Raises PublishError on any failure."""
    auth = target.auth
    path = Path(html_path)

    # 1. login inputs
    if isinstance(auth, WebIdentityAuth):
        if not token or not token.strip():
            raise InputError("job identity token is empty")
    elif token is not None:
        raise InputError("a token was given, but this target logs in with an SSO profile")

    # 2. name
    safe_filename(path.name)

    # 3. file
    try:
        size = path.stat().st_size
        if size > target.max_bytes:
            raise InputError(f"{path} is {size} bytes; the limit is {target.max_bytes}")
        body = path.read_bytes()
    except OSError as err:
        raise InputError(f"cannot read {path}: {err}") from err
    if not body:
        raise InputError(f"{path} is empty")

    # 4. key
    key = build_key(target.prefix, path.name, object_id or uuid.uuid4(),
                    target.include_filename_in_url)

    # 5. credentials
    if isinstance(auth, WebIdentityAuth):
        creds = web_identity_credentials(sts_client or unsigned_sts_client(target.region),
                                         auth.role_arn, token.strip(), session_name(job_id))
    else:
        creds = (sso_loader or load_sso_credentials)(auth.profile, target.region)
        check_sso_identity(sts_client or signed_sts_client(target.region, creds), auth)

    # 6. upload and result
    upload((s3_client_factory or s3_client)(target.region, creds), body, target.bucket, key,
           target.cache_control)
    return PublishResult(url=build_url(target.domain, key), bucket=target.bucket, key=key,
                         size=len(body), sha256=hashlib.sha256(body).hexdigest())
```

**Verification:** `uv run pytest tests/test_publisher.py`, all tests green.

---

## 11. Milestone 9 — CLI (ported + new, TDD)

### Red: write tests first

```python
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
```

### Green: implement `cli.py`

```python
# src/publish_html/cli.py
"""publish-html: publish one HTML file and print its URL. Errors are one redacted line on stderr."""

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
        print(f"ERROR: {redact(err, token)}", file=sys.stderr)
        return 1
    except Exception as err:  # noqa: BLE001 - last line of defence: never print a traceback
        print(f"ERROR: unexpected {type(err).__name__} (message not shown)", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result)) if args.json else result.url)
    return 0


def entry() -> None:
    sys.exit(main())
```

Also write the package `README.md` (usage for both publishers; link to `specification/`) and
`CHANGELOG.md`:

```markdown
# Changelog

## 0.1.0 — unreleased
- Publishing code moved from eggd_publish_html (DI-4174) into a shared package.
- New `sso_profile` login for publishing from Claude Code, with a GetCallerIdentity guard.
- Config schema v2: `auth` block, `max_bytes`.
- Intentional changes from eggd_publish_html: STS session-name fallback is `publish-html`;
  the `.html` name check runs even when the filename is not in the URL.
```

**Verification:**
```bash
uv run ruff check --fix src tests   # import ordering only; review the diff
uv run pytest --cov --cov-fail-under=95 && uv run ruff check src tests && uv run bandit -q -r src
```
All tests green, coverage ≥ 95%, no ruff or bandit findings. (When the sketches in this file
were extracted and run, 118 tests passed with 99.7% coverage.)

---

## 12. Milestone 10 — AWS setup (Terraform, PR3)

### 12.1 Move the files

From `eggd_publish_html` (branch `DI-4174_aws_config_terraform`), copy `infra/bootstrap-state-bucket.sh`,
`infra/check_tls_policy.py`, `infra/terraform/.terraform.lock.hcl`, `terraform.tfvars.example`
and `tests/allowed_cidrs.tftest.hcl` unchanged. `versions.tf` is copied with **the same backend
key** (`eggd_publish_html/terraform.tfstate`). Only the `Repo` tag changes, to
`eastgenomics/publish-html`; that is an in-place tag update.

Then split `main.tf` as follows. Resource bodies not shown are copied verbatim from `main.tf`,
with the variable references changed as noted.

### 12.2 Red: Terraform tests first

```hcl
# infra/terraform/tests/sites.tftest.hcl
mock_provider "aws" {}
mock_provider "aws" {
  alias = "us_east_1"
}

variables {
  allowed_cidrs = ["192.0.2.0/24"]
  dnanexus_apps = ["eggd_publish_html", "eggd_other_app"]
}

run "claude_code_site" {
  command = apply

  assert {
    condition     = anytrue([for r in module.claude_code.lifecycle_rules : try(r.expiration[0].days, 0) == 365])
    error_message = "Claude Code pages must expire after 365 days"
  }
  assert {
    condition     = module.claude_code.web_acl_id == aws_wafv2_web_acl.site.arn
    error_message = "Claude Code distribution must use the shared web ACL"
  }
  assert {
    condition     = module.claude_code.ipv6_enabled == false
    error_message = "IPv6 must be off (the WAF allow-list is IPv4 only)"
  }
  assert {
    condition     = module.claude_code.fqdn == "pages.east.genomics-resources.uk"
    error_message = "unexpected Claude Code hostname"
  }
}

run "dnanexus_site_unchanged" {
  command = apply

  assert {
    condition     = anytrue([for r in module.dnanexus.lifecycle_rules : try(r.expiration[0].days, 0) == 100])
    error_message = "DNAnexus pages must still expire after 100 days"
  }
  assert {
    condition     = module.dnanexus.fqdn == "east.genomics-resources.uk"
    error_message = "DNAnexus hostname must not change"
  }
  assert {
    condition     = module.dnanexus.bucket_name == "cancer-igv"
    error_message = "DNAnexus bucket must not change"
  }
}

run "dnanexus_trust_lists_every_app" {
  command = apply

  assert {
    condition = toset(flatten([
      for s in data.aws_iam_policy_document.dnanexus_trust.statement : [
        for c in s.condition : c.values if c.variable == "job-oidc.dnanexus.com:sub"
      ]
    ])) == toset([
      "app_name;eggd_publish_html;project_id;project-*",
      "app_name;eggd_other_app;project_id;project-*",
    ])
    error_message = "trust policy must allow exactly the apps in var.dnanexus_apps"
  }
  assert {
    condition = alltrue([
      for s in data.aws_iam_policy_document.dnanexus_upload.statement :
      anytrue([for c in s.condition : c.variable == "s3:if-none-match" && contains(c.values, "*")])
    ])
    error_message = "DNAnexus upload must be create-only"
  }
}
```

Expected failure: `terraform test` reports unknown module `module.claude_code` and unknown
data sources until the files below exist. If an attribute path in an assertion doesn't match the
pinned provider's schema (for example, `rule` as a set rather than a list), adjust the expression
in the test, not the resource.

### 12.3 Green: the module

```hcl
# infra/terraform/modules/site/variables.tf
variable "name"                    { type = string }  # names OAC/headers; "eggd-publish-html" for DNAnexus keeps existing names
variable "fqdn"                    { type = string }
variable "zone_id"                 { type = string }
variable "bucket_name"             { type = string }
variable "prefix"                  { type = string }
variable "retention_days"          { type = number }
variable "web_acl_arn"             { type = string }
variable "headers_policy_id"       { type = string }
variable "cache_policy_id"         { type = string }  # passed in: no data sources in the module
variable "log_bucket_id"           { type = string }
variable "log_bucket_domain_name"  { type = string }
variable "cloudfront_log_prefix"   { type = string }  # "cloudfront/" for DNAnexus (unchanged)
```

```hcl
# infra/terraform/modules/site/main.tf
terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.us_east_1]
    }
  }
}

locals {
  object_arn = "${aws_s3_bucket.site.arn}/${var.prefix}/*"
}

# Copied from main.tf with var.* references unchanged in meaning (checkov skip comments kept):
#   aws_s3_bucket.site, aws_s3_bucket_ownership_controls.site,
#   aws_s3_bucket_public_access_block.site,
#   aws_s3_bucket_server_side_encryption_configuration.site,
#   aws_s3_bucket_lifecycle_configuration.site (expiration { days = var.retention_days }),
#   data.aws_iam_policy_document.site_bucket + aws_s3_bucket_policy.site,
#   aws_acm_certificate.site (domain_name = var.fqdn), aws_route53_record.cert_validation,
#   aws_acm_certificate_validation.site, aws_route53_record.site (name = var.fqdn),
#   aws_cloudfront_origin_access_control.site.

resource "aws_s3_bucket_logging" "site" {
  bucket        = aws_s3_bucket.site.id
  target_bucket = var.log_bucket_id
  target_prefix = "s3/${var.bucket_name}/"
}

resource "aws_cloudfront_distribution" "site" {
  # checkov skip comments copied from main.tf
  enabled         = true
  comment         = "${var.name}: ${var.fqdn}/${var.prefix}/ (hospital network only)"
  aliases         = [var.fqdn]
  price_class     = "PriceClass_100"
  http_version    = "http2and3"
  is_ipv6_enabled = false
  web_acl_id      = var.web_acl_arn

  origin {
    origin_id                = "s3-${var.bucket_name}"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  default_cache_behavior {
    target_origin_id           = "s3-${var.bucket_name}"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = var.cache_policy_id
    response_headers_policy_id = var.headers_policy_id
  }

  logging_config {
    bucket          = var.log_bucket_domain_name
    prefix          = var.cloudfront_log_prefix
    include_cookies = false
  }

  restrictions {
    geo_restriction { restriction_type = "none" }
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.site.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }
}
```

```hcl
# infra/terraform/modules/site/outputs.tf
output "bucket_name"      { value = aws_s3_bucket.site.bucket }
output "bucket_arn"       { value = aws_s3_bucket.site.arn }
output "object_arn"       { value = local.object_arn }
output "distribution_arn" { value = aws_cloudfront_distribution.site.arn }
output "fqdn"             { value = var.fqdn }
output "web_acl_id"       { value = aws_cloudfront_distribution.site.web_acl_id }
output "ipv6_enabled"     { value = aws_cloudfront_distribution.site.is_ipv6_enabled }
output "lifecycle_rules"  { value = aws_s3_bucket_lifecycle_configuration.site.rule }
```

### 12.4 Green: the root

```hcl
# infra/terraform/variables.tf  (additions; app_name is replaced by dnanexus_apps)
variable "dnanexus_apps" {
  description = "DNAnexus apps allowed to publish to the DNAnexus site (bare names). Each can write to the same prefix."
  type        = list(string)
  default     = ["eggd_publish_html"]
  validation {
    condition     = length(var.dnanexus_apps) > 0 && alltrue([for a in var.dnanexus_apps : can(regex("^[a-z0-9_.-]+$", a))])
    error_message = "dnanexus_apps must be a non-empty list of bare app names."
  }
}

variable "claude_code_subdomain"      { type = string, default = "pages" }   # pages.<subdomain>.<parent_domain>
variable "claude_code_bucket_name"    { type = string, default = "binfx-claude-pages" }
variable "claude_code_prefix"         { type = string, default = "claude" }
variable "claude_code_retention_days" { type = number, default = 365 }
```

(Write each variable block on multiple lines as `terraform fmt` requires. The single-line form
above is only to keep this spec short.)

```hcl
# infra/terraform/shared.tf
# Copied from main.tf unchanged: aws_iam_openid_connect_provider.dnanexus + its data source,
# the logs bucket and all its controls/ACL, aws_wafv2_ip_set.hospital, aws_wafv2_web_acl.site,
# aws_route53_zone.site, aws_cloudfront_response_headers_policy.site, the data sources
# (cache policy, canonical user IDs). One change, in data.aws_iam_policy_document.logs_bucket:

#   condition {
#     test     = "ArnLike"
#     variable = "aws:SourceArn"
#     values   = [module.dnanexus.bucket_arn, module.claude_code.bucket_arn]
#   }

locals {
  fqdn      = "${var.subdomain}.${var.parent_domain}"
  oidc_host = "job-oidc.dnanexus.com"
  oidc_arn  = var.create_oidc_provider ? aws_iam_openid_connect_provider.dnanexus[0].arn : data.aws_iam_openid_connect_provider.dnanexus[0].arn
}
```

```hcl
# infra/terraform/sites.tf
module "dnanexus" {
  source    = "./modules/site"
  providers = { aws = aws, aws.us_east_1 = aws.us_east_1 }

  name                   = var.name           # "eggd-publish-html": existing names unchanged
  fqdn                   = local.fqdn         # east.genomics-resources.uk
  zone_id                = aws_route53_zone.site.zone_id
  bucket_name            = var.bucket_name    # cancer-igv
  prefix                 = var.prefix         # igv
  retention_days         = var.retention_days # 100
  web_acl_arn            = aws_wafv2_web_acl.site.arn
  headers_policy_id      = aws_cloudfront_response_headers_policy.site.id
  cache_policy_id        = data.aws_cloudfront_cache_policy.caching_optimized.id
  log_bucket_id          = aws_s3_bucket.logs.id
  log_bucket_domain_name = aws_s3_bucket.logs.bucket_domain_name
  cloudfront_log_prefix  = "cloudfront/"

  depends_on = [aws_s3_bucket_acl.logs]  # CloudFront logging needs the ACL grant first
}

module "claude_code" {
  source    = "./modules/site"
  providers = { aws = aws, aws.us_east_1 = aws.us_east_1 }

  name                   = "claude-code-pages"
  fqdn                   = "${var.claude_code_subdomain}.${local.fqdn}"
  zone_id                = aws_route53_zone.site.zone_id
  bucket_name            = var.claude_code_bucket_name
  prefix                 = var.claude_code_prefix
  retention_days         = var.claude_code_retention_days
  web_acl_arn            = aws_wafv2_web_acl.site.arn
  headers_policy_id      = aws_cloudfront_response_headers_policy.site.id
  cache_policy_id        = data.aws_cloudfront_cache_policy.caching_optimized.id
  log_bucket_id          = aws_s3_bucket.logs.id
  log_bucket_domain_name = aws_s3_bucket.logs.bucket_domain_name
  cloudfront_log_prefix  = "cloudfront-claude-code/"

  depends_on = [aws_s3_bucket_acl.logs]
}
```

```hcl
# infra/terraform/publishers.tf
data "aws_iam_policy_document" "dnanexus_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = [var.audience]
    }
    condition {
      test     = "StringLike"
      variable = "${local.oidc_host}:sub"
      values   = [for app in var.dnanexus_apps : "app_name;${app};project_id;project-*"]
    }
  }
}

resource "aws_iam_role" "upload" {
  name                 = var.role_name
  description          = "Assumed by DNAnexus apps (${join(", ", var.dnanexus_apps)}) to upload HTML to s3://${var.bucket_name}/${var.prefix}/"
  assume_role_policy   = data.aws_iam_policy_document.dnanexus_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "dnanexus_upload" {
  statement {
    sid       = "PutPublishedHtmlCreateOnly"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = [module.dnanexus.object_arn]
    condition {
      test     = "StringEquals"
      variable = "s3:if-none-match"
      values   = ["*"]
    }
  }
}

resource "aws_iam_role_policy" "upload" {
  name   = "put-published-html"
  role   = aws_iam_role.upload.id
  policy = data.aws_iam_policy_document.dnanexus_upload.json
}
```

```hcl
# infra/terraform/moved.tf — every resource that moved into module.dnanexus keeps its state
moved {
  from = aws_s3_bucket.site
  to   = module.dnanexus.aws_s3_bucket.site
}
moved {
  from = aws_s3_bucket_logging.site
  to   = module.dnanexus.aws_s3_bucket_logging.site
}
moved {
  from = aws_s3_bucket_ownership_controls.site
  to   = module.dnanexus.aws_s3_bucket_ownership_controls.site
}
moved {
  from = aws_s3_bucket_public_access_block.site
  to   = module.dnanexus.aws_s3_bucket_public_access_block.site
}
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.site
  to   = module.dnanexus.aws_s3_bucket_server_side_encryption_configuration.site
}
moved {
  from = aws_s3_bucket_lifecycle_configuration.site
  to   = module.dnanexus.aws_s3_bucket_lifecycle_configuration.site
}
moved {
  from = aws_s3_bucket_policy.site
  to   = module.dnanexus.aws_s3_bucket_policy.site
}
moved {
  from = aws_acm_certificate.site
  to   = module.dnanexus.aws_acm_certificate.site
}
moved {
  from = aws_route53_record.cert_validation
  to   = module.dnanexus.aws_route53_record.cert_validation
}
moved {
  from = aws_acm_certificate_validation.site
  to   = module.dnanexus.aws_acm_certificate_validation.site
}
moved {
  from = aws_route53_record.site
  to   = module.dnanexus.aws_route53_record.site
}
moved {
  from = aws_cloudfront_origin_access_control.site
  to   = module.dnanexus.aws_cloudfront_origin_access_control.site
}
moved {
  from = aws_cloudfront_distribution.site
  to   = module.dnanexus.aws_cloudfront_distribution.site
}
```

`outputs.tf` keeps the existing outputs (re-pointed at `module.dnanexus`), and adds
`claude_code_url_base = "https://${module.claude_code.fqdn}/${var.claude_code_prefix}/"` and
`claude_code_bucket = module.claude_code.bucket_name`.

### 12.5 Green: Identity Center permission set

```hcl
# infra/identity-center/main.tf  (separate root and state; applied by the Identity Center admin)
data "aws_ssoadmin_instances" "this" {}

locals {
  instance_arn = tolist(data.aws_ssoadmin_instances.this.arns)[0]
}

resource "aws_ssoadmin_permission_set" "publish" {
  name             = var.permission_set_name   # "claude-code-publish"
  description      = "Publish HTML pages from Claude Code to s3://${var.bucket_name}/${var.prefix}/ (create-only)"
  instance_arn     = local.instance_arn
  session_duration = "PT1H"
}

data "aws_iam_policy_document" "publish" {
  statement {
    sid       = "PutClaudeCodePagesCreateOnly"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["arn:aws:s3:::${var.bucket_name}/${var.prefix}/*"]
    condition {
      test     = "StringEquals"
      variable = "s3:if-none-match"
      values   = ["*"]
    }
  }
}

resource "aws_ssoadmin_permission_set_inline_policy" "publish" {
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.publish.arn
  inline_policy      = data.aws_iam_policy_document.publish.json
}

resource "aws_ssoadmin_account_assignment" "publishers" {
  for_each           = { for a in var.assignments : "${a.principal_type}:${a.principal_id}" => a }
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.publish.arn
  principal_type     = each.value.principal_type   # "USER" for the pilot, "GROUP" at rollout
  principal_id       = each.value.principal_id
  target_type        = "AWS_ACCOUNT"
  target_id          = var.target_account_id       # "380277572095"
}
```

`variables.tf` declares `permission_set_name` (default `claude-code-publish`, validated
≤ 32 chars), `bucket_name`, `prefix`, `target_account_id`, and
`assignments = list(object({ principal_type = string, principal_id = string }))` (no default;
it's set in a gitignored tfvars). `versions.tf` uses its own backend key,
`publish-html/identity-center.tfstate`, in whichever account the administrator chooses.

Also write `docs/operations.md`, covering the procedures in REFERENCE.md §8.

**Verification:**
```bash
for d in infra/terraform infra/identity-center; do
  terraform -chdir=$d fmt -check -recursive && terraform -chdir=$d init -backend=false -input=false && terraform -chdir=$d validate || exit 1
done
terraform -chdir=infra/terraform test && checkov -d infra --quiet --compact
```
All commands succeed with no checkov failures (skips carry a reason comment).

**Human gate before merging PR3:** with AWS credentials, run `terraform -chdir=infra/terraform init`
(real backend) and `terraform plan`. Paste the summary line into the PR. It must read
`… to add, … to change, 0 to destroy`, with no `must be replaced` in the output.

---

## 13. Milestone 11 — CI (PR4)

### 13.1 Lock files

```bash
uv pip compile pyproject.toml --extra dev --generate-hashes -o ci/requirements-test.txt
printf 'checkov\n' > ci/requirements-checkov.in
uv pip compile ci/requirements-checkov.in --generate-hashes -o ci/requirements-checkov.txt
```

### 13.2 Workflows

Pin every action to a full commit SHA, with the tag in a comment. Look up the SHAs when writing
the files; `<sha>` below is a placeholder and must not be committed.

```yaml
# .github/workflows/test.yml
name: test
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  pytest:
    runs-on: ubuntu-24.04
    strategy:
      matrix:
        python: ["3.10", "3.12"]
    steps:
      - uses: actions/checkout@<sha> # v4
      - uses: actions/setup-python@<sha> # v5
        with:
          python-version: ${{ matrix.python }}
      - run: python -m pip install --require-hashes -r ci/requirements-test.txt
      - run: python -m pip install --no-deps -e .
      - run: python -m pytest --cov --cov-fail-under=95
      - run: python -m ruff check src tests
      - run: python -m bandit -q -r src
      - run: python -m pip_audit -r ci/requirements-test.txt --require-hashes
```

```yaml
# .github/workflows/terraform.yml
name: terraform
on:
  pull_request:
    paths: ["infra/**", ".github/workflows/terraform.yml"]
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@<sha> # v4
      - uses: hashicorp/setup-terraform@<sha> # v3
        with:
          terraform_version: "1.10.5"
      - run: |
          for d in infra/terraform infra/identity-center; do
            terraform -chdir=$d fmt -check -recursive
            terraform -chdir=$d init -backend=false -input=false
            terraform -chdir=$d validate
          done
      - run: terraform -chdir=infra/terraform test
      - uses: actions/setup-python@<sha> # v5
        with:
          python-version: "3.12"
      - run: python -m pip install --require-hashes -r ci/requirements-checkov.txt
      - run: checkov -d infra --quiet --compact
```

```yaml
# .github/workflows/release.yml
name: release
on:
  push:
    tags: ["v*"]
permissions:
  contents: write
jobs:
  wheel:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@<sha> # v4
      - uses: astral-sh/setup-uv@<sha> # v3
      - name: Check the tag matches the package version
        run: test "v$(grep -Po '(?<=^version = ")[^"]+' pyproject.toml)" = "${GITHUB_REF_NAME}"
      - run: uv build --wheel
      - run: cd dist && sha256sum *.whl > SHA256SUMS
      - run: gh release create "${GITHUB_REF_NAME}" dist/*.whl dist/SHA256SUMS --verify-tag --notes-file CHANGELOG.md
        env:
          GH_TOKEN: ${{ github.token }}
```

No workflow has AWS credentials. Terraform plan and apply stay manual (human gate in M10).

**Verification:** on the PR4 branch, `gh pr checks <PR4>` shows `test` (both matrix entries) and
`terraform` passing. After merge, `git tag v0.1.0 && git push origin v0.1.0` (human) produces a
release with `publish_html-0.1.0-py3-none-any.whl` and `SHA256SUMS`.

---

## 14. Milestone 12 — `eggd_publish_html` becomes a wrapper (PR5, other repo)

Only after open question §11.3 is agreed with the DI-4174 owner.

1. Download the `v0.1.0` wheel and its `SHA256SUMS` from the release, and check them. Copy the wheel to `resources/home/dnanexus/packages/`, and append its line to `resources/home/dnanexus/packages/SHA256SUMS`.
2. Replace `resources/home/dnanexus/publish_html/config.json` with the v2 schema (REFERENCE.md §2.2, `dnanexus.json`).
3. Delete `resources/home/dnanexus/publish_html/publish_html.py` and `tests/test_publish_html.py`. Their tests now live in `publish-html`.
4. Edit `src/code.sh`. Only the audience lookup and the publish command change:

```bash
    audience=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["auth"]["audience"])' "${CONFIG}")
    # … token block unchanged …
    url=$(/tmp/phenv/bin/publish-html \
        --html "${html_path}" \
        --config "${CONFIG}" \
        --token-file "${token_file}" \
        --job-id "${DX_JOB_ID}")
```

5. Add `tests/test_vendored_publish_html.py`:

```python
"""The app ships a pinned publish-html wheel and a config the library accepts."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "resources/home/dnanexus/packages"
CONFIG = ROOT / "resources/home/dnanexus/publish_html/config.json"


def test_exactly_one_pinned_publish_html_wheel():
    wheels = sorted(PACKAGES.glob("publish_html-*.whl"))
    assert len(wheels) == 1 and re.fullmatch(r"publish_html-\d+\.\d+\.\d+-py3-none-any\.whl", wheels[0].name)
    sums = dict(line.split()[::-1] for line in (PACKAGES / "SHA256SUMS").read_text().splitlines())
    assert sums[wheels[0].name] == hashlib.sha256(wheels[0].read_bytes()).hexdigest()


def test_shipped_config_loads_with_the_vendored_library(tmp_path):
    wheel = next(PACKAGES.glob("publish_html-*.whl"))
    code = ("import sys; from publish_html.config import load_config; "
            "t = load_config(sys.argv[1]); "
            "assert (t.bucket, t.prefix, t.domain, t.max_bytes) == "
            "('cancer-igv', 'igv', 'east.genomics-resources.uk', 209715200)")
    subprocess.run([sys.executable, "-c", code, str(CONFIG)], check=True,
                   env={"PYTHONPATH": str(wheel)})
```

6. Update `tests/test_app_layout.py` for the removed script, the new wheel and the new config shape.
7. Delete `infra/terraform/`, `infra/bootstrap-state-bucket.sh` and `infra/check_tls_policy.py`, with their tests. Keep `infra/s3_network_ranges.py`, `infra/s3_ip_ranges.json` and the `s3-ranges` workflow, because they maintain `dxapp.json`'s `access.network`. The hosts the app reaches are unchanged.
8. Update the README (the library, where Terraform now lives) and `docs/compliance/261029_compliance_assessment.md` (vendored library and version, test evidence location).

**Verification:** `python -m pytest -q` in the app repo is green. **Human:** `dx build` the app
into a test project, then run it on a small `.html` test file. The job succeeds, `url` matches
`https://east.genomics-resources.uk/igv/<uuid>.html`, and the page opens from the hospital network.

---

## 15. Milestone 13 — `publish-page` skill (PR6, other repo) and pilot

### 15.1 Files in `eastgen-plugin`

```
skills/publish-page/
├── SKILL.md
└── claude-code.json     # identical to publish-html targets/claude-code.json
```

```markdown
---
name: publish-page
description: Publish a single self-contained HTML page (chart, explainer, small interactive tool) to the team's hospital-network-only site and return its URL. Use instead of a Claude Artifact when a page, not a document, is the right output. Write-ups, plans and anything people discuss go to Confluence instead.
---

# Publish a page to pages.east.genomics-resources.uk

Pages are create-only (a fix means a new URL), last about one year, and open only from the
hospital network. Anyone on the network with the link can open them.

## 1. Is a page the right output?
- A write-up, plan, report or meeting notes → Confluence, not this skill.
- Something visual or interactive (Plotly chart, explainer with diagrams, small calculator) → continue.

## 2. Content rules (check before building, and again before publishing)
- No patient-identifiable data: no names, NHS numbers, dates of birth, hospital or sample IDs.
- No per-sample variant-level data (positions, HGVS, VAF, classifications), even aggregated,
  until IG has ruled. If the user needs that, say so and stop.
- No credentials, tokens or internal hostnames that aren't already public.

## 3. Build
- One self-contained `.html` file in the session scratchpad. Libraries may load from public
  CDNs (for example Plotly from cdn.plot.ly). No other local files.
- At most 20 MiB.
- Read the finished file in full before publishing.

## 4. Ask before publishing
Show the user the title, a one-line summary, the file size, and the fact that it can't be
edited or removed without an admin. Publish only after they say yes.

## 5. Publish
Check the tool is installed with `command -v publish-html`. If it isn't, ask the user to run
`! uv tool install git+https://github.com/eastgenomics/publish-html@v0.1.0`.

Run, as a single command:

    publish-html --config <this skill's directory>/claude-code.json --html <file> --json

The command needs these hosts: portal.sso.eu-west-2.amazonaws.com, oidc.eu-west-2.amazonaws.com,
sts.eu-west-2.amazonaws.com and binfx-claude-pages.s3.eu-west-2.amazonaws.com. In auto mode,
list them in allowed_domains.

- `SSO login needed`: ask the user to run `! aws sso login --profile claude-code-publish`, then retry once.
- `refusing to publish: credentials are for role …`: stop and tell the user their
  claude-code-publish profile points at the wrong role. Don't try another profile.
- Any other `ERROR:` line: report it as it is, and don't retry under a different identity.

## 6. Report
Give the URL first, then: opens on the hospital network only; expires in about a year;
create-only.

## Never
- Never run `aws` commands yourself, and never use any AWS profile other than `claude-code-publish`.
- Never read, print or copy anything under `~/.aws`.
- Never publish a file you haven't read in full.
```

**Verification:** the plugin repo's existing skill checks pass (frontmatter valid; `name`
matches the directory), and `diff skills/publish-page/claude-code.json <publish-html>/targets/claude-code.json`
prints nothing.

### 15.2 Pilot checklist (human, pilot user only)

1. The Identity Center admin applies `infra/identity-center` with the pilot user's assignment; the user adds the profile (REFERENCE.md §4).
2. `PR3` has been applied, and `pages.east.genomics-resources.uk` resolves, with the certificate valid.
3. `! uv tool install git+https://github.com/eastgenomics/publish-html@v0.1.0`, then `! aws sso login --profile claude-code-publish`.
4. Ask Claude Code for a synthetic Plotly page and confirm the publish. Expected: a URL that opens on the hospital network, and a 403 from a phone off Wi-Fi.
5. Point the profile at an admin permission set temporarily and publish again. Expected: `refusing to publish …` and no object in the bucket.
6. Let the SSO token expire (or delete `~/.aws/sso/cache/*`) and publish. Expected: the skill asks for `! aws sso login`. Record whether in-sandbox refresh works (DESIGN.md limitation 8.6).
7. Run take-down (REFERENCE.md §8.1) on the test page, and confirm the 403/404 after invalidation.
8. Record the results on the Jira issue. Decide rollout only after open question §11.6 is closed.

---

## 16. Final checks

```bash
# publish-html repo, on the PR4 branch (== dev)
uv run pytest --cov --cov-fail-under=95
uv run ruff check src tests
uv run bandit -q -r src
uv run pip-audit -r ci/requirements-test.txt --require-hashes
for d in infra/terraform infra/identity-center; do terraform -chdir=$d fmt -check -recursive; terraform -chdir=$d init -backend=false -input=false; terraform -chdir=$d validate; done
terraform -chdir=infra/terraform test
checkov -d infra --quiet --compact
git diff --stat dev pr4-ci                         # empty
grep -rnE 'print\(.*(token|secret|credentials)' src && exit 1 || true
grep -rn 'str(err)' src && exit 1 || true
```

Human gates: the M10 plan shows `0 to destroy` and no replacements; the M12 DNAnexus test job
succeeds; the M13 pilot checklist is complete.

## 17. Future work (not in v0.1)

- Per-app prefixes and roles for DNAnexus publishers (limitation 8.10).
- CloudTrail S3 data events for a complete upload audit.
- An admin `take-down` subcommand (delete plus invalidation) with its own permission set.
- A team-wide `claudeMd` line pointing to the `publish-page` skill once the pilot ends.
- Evaluating plannotator/artifact-server if comments and versions are needed (DESIGN.md §11.9).
