"""Fail on any pip-audit finding except in the named packages.

Used on Python 3.10 only: there the lock resolves filelock 4.1.0 (a pip-audit dependency, CI
only), the last release that supports 3.10; every fixed filelock release needs Python >= 3.11.

  python -m pip_audit ... -f json -o audit.json; python ci/check_audit.py audit.json filelock
"""

import json
import sys


def main(path: str, allowed: list[str]) -> int:
    with open(path) as handle:
        report = json.load(handle)
    blocking, accepted = [], []
    for dep in report["dependencies"]:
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
