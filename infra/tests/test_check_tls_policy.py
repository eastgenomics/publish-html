"""infra/check_tls_policy.py: which bucket policies count as 'TLS-only'. Ported unchanged from
eggd_publish_html (only the import path differs). Run with: python -m pytest infra/tests"""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_tls_policy import denies_insecure_transport  # noqa: E402 - import after the sys.path insert above

GOOD = {
    "Effect": "Deny",
    "Principal": "*",
    "Action": "s3:*",
    "Resource": ["arn:aws:s3:::b", "arn:aws:s3:::b/*"],
    "Condition": {"Bool": {"aws:SecureTransport": "false"}},
}


def policy(**changes):
    st = copy.deepcopy(GOOD)
    for key, value in changes.items():
        if value is None:
            st.pop(key)
        else:
            st[key] = value
    return {"Statement": [st]}


def test_accepts_full_deny():
    assert denies_insecure_transport(policy(), "b")


def test_accepts_equivalent_forms():
    p = policy(Principal={"AWS": "*"}, Action=["s3:*"],
               Condition={"Bool": {"aws:securetransport": False}})
    assert denies_insecure_transport(p, "b")


def test_accepts_the_deployed_shape():
    """Shape written by infra/bootstrap-state-bucket.sh and the site buckets' policies."""
    p = {"Version": "2012-10-17", "Statement": [dict(GOOD, Sid="DenyInsecureTransport")]}
    assert denies_insecure_transport(p, "b")


@pytest.mark.parametrize("changes", [
    {"Effect": "Allow", "Condition": {"Bool": {"aws:SecureTransport": "true"}}},
    {"Resource": ["arn:aws:s3:::b/*"]},
    {"Resource": ["arn:aws:s3:::other", "arn:aws:s3:::other/*"]},
    {"Action": "s3:GetObject"},
    {"Principal": {"AWS": "arn:aws:iam::1:root"}},
    {"Condition": {"Bool": {"aws:SecureTransport": "false"},
                   "StringEquals": {"aws:PrincipalOrgID": "o-1"}}},
    {"Condition": {"Bool": {"aws:SecureTransport": "true"}}},
    {"Condition": None},
    {"NotPrincipal": {"AWS": "arn:aws:iam::1:root"}},
])
def test_rejects_narrower_or_wrong_statements(changes):
    assert not denies_insecure_transport(policy(**changes), "b")


def test_rejects_empty_policy():
    assert not denies_insecure_transport({}, "b")
