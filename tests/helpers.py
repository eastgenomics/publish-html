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
