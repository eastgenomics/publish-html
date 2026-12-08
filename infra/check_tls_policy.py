#!/usr/bin/env python3
"""Exit 0 if a bucket policy (JSON on stdin) denies all non-TLS access to a bucket.

Required: a Deny statement for every principal and all s3 actions, covering the bucket and
its objects, whose only condition is aws:SecureTransport = false. Any other condition, or a
NotPrincipal/NotAction/NotResource, would narrow the Deny, so it does not count.

  aws s3api get-bucket-policy --bucket B --query Policy --output text | check_tls_policy.py B
"""
import json
import sys


def _as_list(value):
    return value if isinstance(value, list) else [value]


def _is_full_tls_deny(statement, bucket):
    arns = {f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"}
    condition = {
        op: {key.lower(): str(val).lower() for key, val in keys.items()}
        for op, keys in statement.get("Condition", {}).items()
    }
    return (
        statement.get("Effect") == "Deny"
        and statement.get("Principal") in ("*", {"AWS": "*"})
        and "s3:*" in _as_list(statement.get("Action", []))
        and arns <= set(_as_list(statement.get("Resource", [])))
        and not ({"NotPrincipal", "NotAction", "NotResource"} & set(statement))
        and condition == {"Bool": {"aws:securetransport": "false"}}
    )


def denies_insecure_transport(policy, bucket):
    return any(_is_full_tls_deny(st, bucket) for st in _as_list(policy.get("Statement", [])))


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        policy = json.load(sys.stdin)
    except ValueError:
        return 1
    return 0 if denies_insecure_transport(policy, argv[1]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
