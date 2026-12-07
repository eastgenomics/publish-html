# publish-html — reference

## 1. AWS operation catalogue

Every call the package makes. Endpoints are pinned (`aws.py`), and configured endpoint overrides are ignored.

| # | Operation | Endpoint | Signed | Publisher | Purpose |
|---|---|---|---|---|---|
| 1 | `sts:AssumeRoleWithWebIdentity` | `https://sts.eu-west-2.amazonaws.com` | No (the token is the credential) | DNAnexus | Token → 900 s role credentials |
| 2 | SSO `GetRoleCredentials` (made by botocore) | `https://portal.sso.eu-west-2.amazonaws.com` | SSO bearer token | Claude Code | SSO token → permission-set role credentials |
| 3 | SSO-OIDC `CreateToken` (botocore refresh only) | `https://oidc.eu-west-2.amazonaws.com` | Refresh token | Claude Code | Refreshes an expiring SSO token (writes `~/.aws/sso/cache`) |
| 4 | `sts:GetCallerIdentity` | `https://sts.eu-west-2.amazonaws.com` | SigV4 | Claude Code | Identity guard |
| 5 | `s3:PutObject` | `https://<bucket>.s3.eu-west-2.amazonaws.com/<key>` | SigV4 | Both | Create-only upload |

### 1.1 `AssumeRoleWithWebIdentity`

Request (form-encoded, unsigned):
```
Action=AssumeRoleWithWebIdentity
Version=2011-06-15
RoleArn=arn:aws:iam::380277572095:role/eggd-publish-html
RoleSessionName=job-J94gP9j4yvZQ91G1QG801XQ6      # session_name(DX_JOB_ID)
WebIdentityToken=<JWT from the token file>          # never logged
DurationSeconds=900
```
Response, as boto3 returns it (only `Credentials` is used):
```json
{"Credentials": {"AccessKeyId": "ASIA…", "SecretAccessKey": "…", "SessionToken": "…",
                 "Expiration": "2026-12-07T12:15:00Z"},
 "AssumedRoleUser": {"Arn": "arn:aws:sts::380277572095:assumed-role/eggd-publish-html/job-…"}}
```
Errors (reported as the code only): `AccessDenied` (trust policy failed: wrong app, `aud` or
`sub`), `InvalidIdentityToken`, `ExpiredTokenException`, `IDPCommunicationError`.

### 1.2 `GetCallerIdentity`

Request: no parameters. Response:
```json
{"UserId": "AROAEXAMPLE:user@example.org", "Account": "380277572095",
 "Arn": "arn:aws:sts::380277572095:assumed-role/AWSReservedSSO_claude-code-publish_0a1b2c3d4e5f6789/user@example.org"}
```
Accepted only if `Arn` fullmatches `^arn:aws:sts::(\d{12}):assumed-role/([^/]+)/.+$`, group 1
equals `account_id`, and group 2 fullmatches `AWSReservedSSO_<permission_set>_[0-9a-f]{16}`.

### 1.3 `PutObject`

```
PUT /<prefix>/<uuid>.html HTTP/1.1
Host: <bucket>.s3.eu-west-2.amazonaws.com
If-None-Match: *
Content-Type: text/html; charset=utf-8
Cache-Control: no-store
Authorization: AWS4-HMAC-SHA256 …
x-amz-security-token: …
<body: the HTML file, unchanged>
```
| Response | Meaning | Raised |
|---|---|---|
| 200 | Created | — |
| 412 `PreconditionFailed` | Key exists | `OverwriteRefused` |
| 409 `ConditionalRequestConflict` | Concurrent write to the same key | `OverwriteRefused` |
| 403 `AccessDenied` | Wrong prefix or bucket, or `If-None-Match` missing (IAM condition) | `UploadError` |
| other | Network or service failure after 3 retries | `UploadError` |

## 2. Target config schema (v2)

### 2.1 Fields

| Key | Type | Rule |
|---|---|---|
| `auth` | object | See below |
| `region` | str | `^[a-z]{2}(-[a-z]+)+-\d$` |
| `bucket` | str | `^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$` (no dots) |
| `prefix` | str | `^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$` |
| `domain` | str | Lower-case hostname, no scheme |
| `cache_control` | str | Sent as `Cache-Control`; `no-store` for both targets |
| `include_filename_in_url` | bool | `false` for both targets (UUID-only URLs) |
| `max_bytes` | int | 1 – 209715200 |

`auth` for `web_identity`:

| Key | Type | Rule |
|---|---|---|
| `method` | str | `"web_identity"` |
| `role_arn` | str | `^arn:aws:iam::\d{12}:role/[\w+=,.@/-]{1,512}$` |
| `audience` | str | Non-blank; must equal Terraform `var.audience` |

`auth` for `sso_profile`:

| Key | Type | Rule |
|---|---|---|
| `method` | str | `"sso_profile"` |
| `profile` | str | `^[A-Za-z0-9._-]{1,64}$`; the `~/.aws/config` profile name |
| `account_id` | str | 12 digits |
| `permission_set` | str | `^[\w+=,.@-]{1,32}$` |

Every key is required, and no others are allowed (at either level). `"TODO"` anywhere is rejected.

### 2.2 The two targets

`targets/dnanexus.json` (the app ships an identical `resources/home/dnanexus/publish_html/config.json`):
```json
{
  "auth": {
    "method": "web_identity",
    "role_arn": "arn:aws:iam::380277572095:role/eggd-publish-html",
    "audience": "eggd-publish-html"
  },
  "region": "eu-west-2",
  "bucket": "cancer-igv",
  "prefix": "igv",
  "domain": "east.genomics-resources.uk",
  "cache_control": "no-store",
  "include_filename_in_url": false,
  "max_bytes": 209715200
}
```

`targets/claude-code.json` (the skill ships an identical `skills/publish-page/claude-code.json`):
```json
{
  "auth": {
    "method": "sso_profile",
    "profile": "claude-code-publish",
    "account_id": "380277572095",
    "permission_set": "claude-code-publish"
  },
  "region": "eu-west-2",
  "bucket": "binfx-claude-pages",
  "prefix": "claude",
  "domain": "pages.east.genomics-resources.uk",
  "cache_control": "no-store",
  "include_filename_in_url": false,
  "max_bytes": 20971520
}
```

Cross-references: `role_arn` = Terraform `aws_iam_role.upload` (`var.role_name`); `audience`
= `var.audience`; `bucket`/`prefix` = the matching site module's inputs; `permission_set` =
`infra/identity-center` `var.permission_set_name`; `profile` = the `~/.aws/config` section in §4.

## 3. IAM and bucket policies

### 3.1 DNAnexus role trust policy (rendered, one app)
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Principal": {"Federated": "arn:aws:iam::380277572095:oidc-provider/job-oidc.dnanexus.com"},
    "Condition": {
      "StringEquals": {"job-oidc.dnanexus.com:aud": "eggd-publish-html"},
      "StringLike":   {"job-oidc.dnanexus.com:sub": "app_name;eggd_publish_html;project_id;project-*"}
    }
  }]
}
```
With several apps, `sub` becomes a list with one pattern per app.

### 3.2 DNAnexus role permission policy
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PutPublishedHtmlCreateOnly",
    "Effect": "Allow",
    "Action": "s3:PutObject",
    "Resource": "arn:aws:s3:::cancer-igv/igv/*",
    "Condition": {"StringEquals": {"s3:if-none-match": "*"}}
  }]
}
```

### 3.3 Permission set `claude-code-publish` inline policy
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PutClaudeCodePagesCreateOnly",
    "Effect": "Allow",
    "Action": "s3:PutObject",
    "Resource": "arn:aws:s3:::binfx-claude-pages/claude/*",
    "Condition": {"StringEquals": {"s3:if-none-match": "*"}}
  }]
}
```
`sts:GetCallerIdentity` needs no permission. Session duration: `PT1H`.

### 3.4 Site bucket policy (each site)
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Sid": "CloudFrontReadPublished", "Effect": "Allow",
     "Principal": {"Service": "cloudfront.amazonaws.com"}, "Action": "s3:GetObject",
     "Resource": "arn:aws:s3:::<bucket>/<prefix>/*",
     "Condition": {"StringEquals": {"AWS:SourceArn": "<this site's distribution ARN>"}}},
    {"Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
     "Resource": ["arn:aws:s3:::<bucket>", "arn:aws:s3:::<bucket>/*"],
     "Condition": {"Bool": {"aws:SecureTransport": "false"}}}
  ]
}
```

## 4. AWS profile for publishing from Claude Code

Add to `~/.aws/config` (the start URL comes from the Identity Center administrator):

```ini
[profile claude-code-publish]
sso_session = eastgen-publish
sso_account_id = 380277572095
sso_role_name = claude-code-publish
region = eu-west-2

[sso-session eastgen-publish]
sso_start_url = https://<identity-center-start-url>/start
sso_region = eu-west-2
sso_registration_scopes = sso:account:access
```

Using a **dedicated** `sso-session` name keeps this login's token cache separate from the
user's other sessions. That's the first step toward open question DESIGN.md §11.6. Log in with
`aws sso login --profile claude-code-publish` (in Claude Code: `! aws sso login --profile claude-code-publish`).

## 5. Network hosts

| Publisher | Hosts | Where they must be allowed |
|---|---|---|
| DNAnexus | `sts.eu-west-2.amazonaws.com`; `cancer-igv.s3.eu-west-2.amazonaws.com` (via AWS S3 CIDRs) | `dxapp.json` `access.network` (unchanged; maintained by `infra/s3_network_ranges.py` in the app repo) |
| Claude Code | `portal.sso.eu-west-2.amazonaws.com`, `oidc.eu-west-2.amazonaws.com`, `sts.eu-west-2.amazonaws.com`, `binfx-claude-pages.s3.eu-west-2.amazonaws.com` | Claude Code sandbox network allow-list (`allowed_domains` per command in auto mode, or the team's managed sandbox settings) |
| Readers | `east.genomics-resources.uk`, `pages.east.genomics-resources.uk`, plus any CDN a page loads | Hospital egress (IPv4) |

`aws.network_hosts(target)` returns the publisher rows for a given target.

## 6. Command-line interface

```
publish-html --html FILE --config FILE [--token-file FILE] [--job-id ID] [--json]
```

| Flag | Required | Meaning |
|---|---|---|
| `--html` | yes | The HTML file (name must end `.html`) |
| `--config` | yes | Target config (§2) |
| `--token-file` | `web_identity` only (refused otherwise) | File holding the DNAnexus job identity token |
| `--job-id` | no | DNAnexus job ID; becomes the STS session name |
| `--json` | no | Print `{"url","bucket","key","size","sha256"}` instead of the bare URL |

Exit codes: `0` success (stdout: URL or JSON); `1` any failure (stderr: one `ERROR: …` line);
`2` bad arguments (argparse).

## 7. Environment variables and dependencies

The package reads **no environment variables of its own**. boto3 reads its usual ones; these matter:

| Variable | Effect here |
|---|---|
| `AWS_CONFIG_FILE` | Where the SSO profile is read from (default `~/.aws/config`) |
| `AWS_ENDPOINT_URL`, `AWS_ENDPOINT_URL_STS`, `AWS_ENDPOINT_URL_S3` | **Ignored** (`ignore_configured_endpoint_urls=True`) |
| `AWS_PROFILE`, `AWS_ACCESS_KEY_ID`, … | Not used: the profile comes from the target config, and clients get explicit credentials |
| `HOME` | Locates `~/.aws/sso/cache` (tests point it at a tmp dir) |
| `DX_JOB_ID` | Read by `code.sh`, passed as `--job-id` |

| Dependency | Purpose | Constraint |
|---|---|---|
| boto3 / botocore | STS, SSO, S3 | `>=1.36,<2` (the app vendors 1.43.121) |
| pytest, pytest-cov | Tests | `>=8`, `>=5` |
| ruff, bandit, pip-audit | Lint, SAST, dependency audit | Hashed lock in `ci/requirements-test.txt` |
| Terraform, hashicorp/aws | Infrastructure | `>=1.10`; provider `>=5.81,<7.0` (unchanged) |
| checkov | IaC scanning | Hashed lock in `ci/requirements-checkov.txt` |

## 8. Operational procedures (copied into `docs/operations.md`)

### 8.1 Take down a page

```bash
aws s3api delete-object --bucket <bucket> --key <prefix>/<uuid>.html --profile <admin-profile>
aws cloudfront create-invalidation --distribution-id <id> --paths "/<prefix>/<uuid>.html" --profile <admin-profile>
```
Record the take-down (who, what, why) on the Jira issue. Copies users have saved can't be recalled.

### 8.2 Allow another DNAnexus app to publish

1. Prefer adding `eggd_publish_html` as a stage in the workflow, which needs no change here.
2. If the app must publish itself, it needs a reviewed PR that adds its bare name to `dnanexus_apps` in `terraform.tfvars`. The app vendors the same wheel and config, and requests its token with `--aud eggd-publish-html --subject_claims app_name --subject_claims project_id`. Note that it then shares the prefix (DESIGN.md limitation 8.10).

### 8.3 Give a person access to publish from Claude Code

Add their user (pilot) or group (rollout) to `assignments` in `infra/identity-center`, and apply.
Rollout to anyone beyond the pilot user waits for DESIGN.md §11.6.

### 8.4 Change the hospital IP allow-list

Edit `allowed_cidrs` in `infra/terraform/terraform.tfvars` (each `/24` or narrower, IPv4), then
plan and apply. Both sites change together, because they share the web ACL.

### 8.5 Release a new library version

Update `version` in `pyproject.toml` and `CHANGELOG.md`, merge, tag `vX.Y.Z`, and let the release
workflow publish the wheel. Then update the skill's install line, and vendor the wheel in the
app with a normal app release (DCB0129 change control).

## 9. Useful links

- AWS STS `AssumeRoleWithWebIdentity`: https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRoleWithWebIdentity.html
- S3 conditional writes and the `s3:if-none-match` condition key: https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html
- IAM Identity Center with the AWS CLI / SDK (`sso-session`): https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html
- botocore Stubber: https://botocore.amazonaws.com/v1/documentation/api/latest/reference/stubber.html
- Terraform `moved` blocks: https://developer.hashicorp.com/terraform/language/modules/develop/refactoring
- Terraform test and `mock_provider`: https://developer.hashicorp.com/terraform/language/tests/mocking
- DNAnexus job identity tokens: DNAnexus documentation, "Job Identity Tokens for Access to Clouds and Third-Party Services"
- App repo and its compliance assessment: `eastgenomics/eggd_publish_html` (branch `DI-4174_aws_config_terraform`), `docs/compliance/261029_compliance_assessment.md`

## 10. Glossary

| Term | Meaning |
|---|---|
| Target | One config file: where pages go and how the publisher logs in |
| Publisher | Who runs the tool: a DNAnexus job (`web_identity`) or a person via Claude Code (`sso_profile`) |
| Site | One bucket plus CloudFront distribution plus hostname (Terraform `modules/site`) |
| Job identity token | Short-lived JWT DNAnexus issues to a running job, naming its app and project |
| Web identity federation | AWS STS exchanging a trusted third-party JWT for role credentials |
| Permission set | IAM Identity Center template that becomes the role `AWSReservedSSO_<name>_<hex>` in each assigned account |
| OAC | CloudFront Origin Access Control: lets only the distribution read the private bucket |
| WAF web ACL | Firewall rules on CloudFront; here, default-block plus the hospital IPv4 set |
| Create-only | Uploads use `If-None-Match: *`, and IAM requires it, so existing objects can't be replaced |
| Identity guard | The `GetCallerIdentity` check that refuses SSO credentials for any other role |
| Stacked PRs | PR2 targets PR1's branch, and so on; merged in order |
