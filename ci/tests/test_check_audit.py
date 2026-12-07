# ruff: noqa: S101 - pytest assertions
"""ci/check_audit.py: which pip-audit JSON reports pass the Python 3.10 gate."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_audit import main  # noqa: E402 - import after the sys.path insert above

VULN = {"id": "CVE-2026-1", "fix_versions": ["9.9"]}


def run(tmp_path, dependencies, allowed=("filelock",)):
    path = tmp_path / "audit.json"
    path.write_text(json.dumps({"dependencies": dependencies, "fixes": []}))
    return main(str(path), list(allowed))


def test_clean_report_passes(tmp_path):
    assert run(tmp_path, [{"name": "boto3", "version": "1.0", "vulns": []}]) == 0


def test_allowed_package_passes(tmp_path, capsys):
    assert run(tmp_path, [{"name": "filelock", "version": "4.1.0", "vulns": [VULN]},
                          {"name": "boto3", "version": "1.0", "vulns": []}]) == 0
    assert "accepted (Python 3.10, no compatible fix): filelock 4.1.0 CVE-2026-1" in capsys.readouterr().out


def test_any_other_finding_fails(tmp_path, capsys):
    assert run(tmp_path, [{"name": "filelock", "version": "4.1.0", "vulns": [VULN]},
                          {"name": "coverage", "version": "7.0", "vulns": [VULN]}]) == 1
    assert "VULNERABLE: coverage 7.0 CVE-2026-1" in capsys.readouterr().out


def test_a_skipped_dependency_fails(tmp_path, capsys):
    assert run(tmp_path, [{"name": "platformdirs", "skip_reason": "Dependency not found on PyPI"}]) == 1
    assert "platformdirs skipped" in capsys.readouterr().out


def test_an_empty_report_fails(tmp_path):
    assert run(tmp_path, []) == 1


def test_a_missing_report_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        main(str(tmp_path / "absent.json"), ["filelock"])
