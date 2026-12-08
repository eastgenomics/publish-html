"""Fail on any pip-audit finding except in the named packages, and on any dependency not audited.

Used on Python 3.10 only: there the lock resolves filelock 4.1.0 (a pip-audit dependency, CI
only), the last release that supports 3.10; every fixed filelock release needs Python >= 3.11.

  python -m pip_audit ... -f json -o audit.json; python ci/check_audit.py audit.json filelock
"""

import json
import sys


def main(path: str, allowed: list[str]) -> int:
    """Return 0 if the pip-audit JSON report at ``path`` passes the gate, 1 if it doesn't.

    Findings in a package named in ``allowed`` are printed as accepted. Any other finding, any
    dependency pip-audit skipped, and a report that lists no dependencies make the gate fail.
    """
    with open(path) as handle:
        report = json.load(handle)
    blocking, accepted = [], []
    if not report.get("dependencies"):
        blocking.append("the report lists no dependencies (did pip-audit run?)")
    for dep in report.get("dependencies", []):
        if dep.get("skip_reason"):  # not audited: never counted as clean
            blocking.append(f"{dep['name']} skipped: {dep['skip_reason']}")
        for vuln in dep.get("vulns", []):
            (accepted if dep["name"] in allowed else blocking).append(
                f"{dep['name']} {dep['version']} {vuln['id']}")
    for line in accepted:
        print(f"accepted (Python 3.10, no compatible fix): {line}")
    for line in blocking:
        print(f"VULNERABLE: {line}")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
