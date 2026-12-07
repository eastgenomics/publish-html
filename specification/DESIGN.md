# publish-html — design

## 1. Problem statement and context

The team needs to put HTML pages where colleagues on the hospital network can open them in a
browser. There are two kinds of publisher:

| | Publishing from Claude Code | Publishing from DNAnexus jobs |
|---|---|---|
| Who | A person, through a Claude Code session on their machine | An unattended job in a DNAnexus pipeline |
| What | Charts, explainers and small tools that would otherwise be Claude Artifacts | Job outputs; today the CNV/IGV viewer pages from `eggd_purple_plotter` |
| Identity | The person's IAM Identity Center (SSO) login | The job's DNAnexus identity token |
| Site | `https://pages.east.genomics-resources.uk/claude/…` | `https://east.genomics-resources.uk/igv/…` |
| Bucket / retention | `binfx-claude-pages`, 365 days | `cancer-igv`, 100 days |
| Size limit | 20 MiB | 200 MiB |

Both need the same core operation: upload one HTML file under a random key, never overwrite,
and return a URL.

The DNAnexus side already exists as `eggd_publish_html` (Jira DI-4174, in development, not yet
released). Its `publish_html.py` is carefully hardened:
- strict config validation;
- a pinned, unsigned STS endpoint, with endpoint overrides ignored;
- 900-second credentials;
- `If-None-Match: *` on every upload;
- JWT redaction in all error output.

This project:

1. Moves that code into a shared, versioned package (`publish-html`) and adds a second login
   method for people (`sso_profile`).
2. Shrinks `eggd_publish_html` to: get the token, call the vendored package.
3. Turns the Terraform into a `site` module used twice: the existing DNAnexus site (no resource
   destroyed or replaced) and a new Claude Code site with its own hostname and bucket, sharing
   one WAF. The DNAnexus role's trust policy takes a **list** of allowed apps.
4. Adds a Claude Code skill that publishes through the CLI with the user's SSO login.

The app's release is the deadline. Restructuring it before release is ordinary development work;
afterwards it would mean a re-release and re-validation of a clinical app.

## 2. External systems

| System | Used for | Auth | Notes |
|---|---|---|---|
| DNAnexus job identity | Proves "this is a job of app X in project Y" | `dx-jobutil-get-identity-token` inside the job | Issuer `https://job-oidc.dnanexus.com`; subject `app_name;<app>;project_id;<project>` |
| AWS STS (eu-west-2) | `AssumeRoleWithWebIdentity` (DNAnexus), `GetCallerIdentity` (Claude Code) | Token (unsigned) / SigV4 | Regional endpoint `sts.eu-west-2.amazonaws.com`, pinned |
| AWS IAM Identity Center | Gives people role credentials for a permission set | Browser login via `aws sso login` | Portal `portal.sso.eu-west-2.amazonaws.com`; token refresh `oidc.eu-west-2.amazonaws.com` |
| Amazon S3 | Stores pages | SigV4 | `PutObject` with `If-None-Match: *` only |
| CloudFront + WAFv2 | Serves pages to the hospital network | None for readers; OAC to S3 | WAF and certificates in us-east-1 |
| Route 53 | Delegated zone `east.genomics-resources.uk` | n/a | `pages.east.genomics-resources.uk` is a record in the same zone |

The full AWS operation catalogue is in REFERENCE.md §1.

## 3. Architecture

```mermaid
flowchart TD
    subgraph CC[Publishing from Claude Code]
        SKILL[publish-page skill] -->|publish-html --config claude-code.json --json| CLI1[cli.py]
        AWSCFG[(~/.aws/config + SSO cache)] -.->|profile claude-code-publish| CRED
    end
    subgraph DX[Publishing from DNAnexus jobs]
        CODE[eggd_publish_html src/code.sh] -->|dx-jobutil-get-identity-token to 0600 file| TOK[(token file)]
        CODE -->|publish-html --config dnanexus.json --token-file| CLI2[cli.py]
    end
    CLI1 --> PUB[publisher.py]
    CLI2 --> PUB
    PUB --> CFG[config.py]
    PUB --> KEYS[keys.py]
    PUB --> CRED[credentials.py]
    PUB --> UP[uploader.py]
    CRED --> AWSM[aws.py]
    UP --> AWSM
    CLI1 --> RED[redact.py]
    CLI2 --> RED
    AWSM -->|AssumeRoleWithWebIdentity, unsigned| STS[(STS eu-west-2)]
    AWSM -->|GetCallerIdentity, signed| STS
    AWSM -->|PutObject If-None-Match: *| S3D[(s3://cancer-igv/igv/)]
    AWSM -->|PutObject If-None-Match: *| S3C[(s3://binfx-claude-pages/claude/)]
    S3D -->|OAC| CFD[CloudFront east.genomics-resources.uk]
    S3C -->|OAC| CFC[CloudFront pages.east.genomics-resources.uk]
    WAF[WAF web ACL: hospital IPv4 allow-list] --- CFD
    WAF --- CFC
    READER[Browser on hospital network] --> CFD
    READER --> CFC
```

### 3.1 Publishing from DNAnexus jobs (`web_identity`)

1. `code.sh` runs `dx-jobutil-get-identity-token --aud <audience> --subject_claims app_name --subject_claims project_id`. Xtrace is off and stderr is discarded. The output goes to a `0600` temp file that a trap removes on exit.
2. `publish-html` reads the token from that file. It never takes the token from argv or the environment.
3. `credentials.web_identity_credentials()` calls `AssumeRoleWithWebIdentity` with `DurationSeconds=900`. It uses an **unsigned** STS client pinned to `https://sts.<region>.amazonaws.com`, with `ignore_configured_endpoint_urls=True`, so the token can only ever reach AWS STS.
4. STS checks the token's signature against DNAnexus's published keys, then the role's trust policy:
   - `aud` must equal the audience;
   - `sub` must match one of `app_name;<allowed app>;project_id;project-*`, for each app in `var.dnanexus_apps` (default `["eggd_publish_html"]`).

   Applets and other apps fail here.
5. The credentials allow only `s3:PutObject` on `cancer-igv/igv/*`, with `s3:if-none-match = *`.

**Other DNAnexus workflows** publish by adding `eggd_publish_html` as a stage. Adding another
app to `var.dnanexus_apps` is possible (REFERENCE.md §8.2) but is a deliberate,
reviewed Terraform change, because every allowed app can write to the same prefix.

**Why the explicit exchange is kept** rather than the standard boto3 chain (`AWS_ROLE_ARN` plus
`AWS_WEB_IDENTITY_TOKEN_FILE`). The chain honours endpoint overrides from the environment and
config files, so the token could be sent elsewhere. It also can't request 900 seconds; it uses
the role default of 3600. The explicit exchange is already tested and is what the app's
compliance assessment describes.

### 3.2 Publishing from Claude Code (`sso_profile`)

1. The person runs `aws sso login --profile claude-code-publish`. In Claude Code this is typed as `! aws sso login …`, so it runs outside the sandbox. The SSO access token is cached in `~/.aws/sso/cache/`.
2. `credentials.load_sso_credentials()` creates `boto3.Session(profile_name=<profile>)` and freezes its credentials. botocore calls the SSO portal's `GetRoleCredentials` for the profile's account and permission set.
3. `credentials.check_sso_identity()` calls `GetCallerIdentity` with those frozen credentials, through a signed STS client pinned to the regional endpoint. The ARN must fully match `arn:aws:sts::<account_id>:assumed-role/AWSReservedSSO_<permission_set>_<16 hex>/<session>`. Anything else raises `IdentityMismatch` before any upload. This stops a misconfigured or admin profile from being used through this tool.
4. The credentials allow only `s3:PutObject` on `binfx-claude-pages/claude/*`, with `s3:if-none-match = *` (permission set inline policy).

## 4. Module responsibilities

### 4.1 `errors.py`

- Defines the exception hierarchy (§6). Every failure the CLI reports is a `PublishError` subclass.
- Must not format AWS or botocore error *messages* into exceptions, only codes (`aws.aws_error_code`).

```python
class PublishError(Exception): ...
class ConfigError(PublishError): ...
class InputError(PublishError): ...
class CredentialError(PublishError): ...
class IdentityMismatch(CredentialError): ...
class UploadError(PublishError): ...
class OverwriteRefused(UploadError): ...
```

### 4.2 `models.py`

Frozen dataclasses only (§5). No I/O.

### 4.3 `config.py`

- Reads a target config JSON and returns a frozen `Target`.
- Validation is strict:
  - missing keys and unknown keys are rejected, at the top level and inside `auth`;
  - types must match exactly (`type(v) is t`, so a `bool` is not an `int`);
  - `"TODO"` placeholders are rejected;
  - regex checks cover the role ARN, region, bucket (no dots), prefix, domain, profile, account ID and permission set;
  - `max_bytes` must be between 1 and 209,715,200 (200 MiB).
- `auth.method` selects the auth dataclass: `web_identity` → `WebIdentityAuth`, `sso_profile` → `SsoProfileAuth`.
- Must not touch the network or AWS config files.

```python
def load_config(path: str | Path) -> Target: ...
```

### 4.4 `keys.py` (ported from `publish_html.py`)

```python
def safe_filename(name: str) -> str: ...      # raises InputError
def build_key(prefix: str, filename: str, object_id, include_filename: bool) -> str: ...  # ValueError on a non-UUID
def build_url(domain: str, key: str) -> str: ...
```

- Must not accept a caller-chosen key. `publish()` passes `uuid.uuid4()` unless a test injects `object_id`.

### 4.5 `redact.py` (ported unchanged)

```python
JWT_RE: re.Pattern
def redact(text, secret: str | None = None) -> str: ...
```

### 4.6 `aws.py`

- `client_options()` returns a **fresh** options dict for each client: connect timeout 10 s, read timeout 60 s, 3 standard retries, `ignore_configured_endpoint_urls=True`. It must be fresh because botocore rewrites the `retries` dict it is given.
- Builds every boto3 client the package uses, always with an explicit regional `endpoint_url` and explicit credentials (or `UNSIGNED`):

```python
def unsigned_sts_client(region: str): ...
def signed_sts_client(region: str, credentials: Credentials): ...
def s3_client(region: str, credentials: Credentials): ...           # virtual-hosted addressing
def aws_error_code(err: BaseException) -> str: ...                  # "Code (HTTP n)" or the class name
def network_hosts(target: Target) -> list[str]: ...                 # hosts this target's calls reach
```

- Must never include `str(err)` in anything it returns.

### 4.7 `credentials.py`

```python
CREDENTIAL_SECONDS = 900
def session_name(raw: str) -> str: ...                              # fallback "publish-html"
def web_identity_credentials(sts_client, role_arn: str, token: str, name: str) -> Credentials: ...
def load_sso_credentials(profile: str, region: str) -> Credentials: ...
def check_sso_identity(sts_client, auth: SsoProfileAuth) -> str: ... # returns the caller ARN
```

`load_sso_credentials` steps:
1. **Open the profile.** Call `boto3.Session(profile_name=profile, region_name=region)`. `ProfileNotFound` → `CredentialError("AWS profile <p> not found; see REFERENCE.md §4")`.
2. **Resolve the credentials.** Call `session.get_credentials()`, then `.get_frozen_credentials()`.
   - If the exception's class name is one of `SSOTokenLoadError`, `UnauthorizedSSOTokenError`, `TokenRetrievalError`, `SSOError`, `NoCredentialsError` or `PendingAuthorizationExpiredError`, raise `CredentialError("SSO login needed: run aws sso login --profile <p>")`.
   - Any other exception → `CredentialError("loading SSO credentials failed: <aws_error_code>")`.
3. **No credentials.** If `get_credentials()` returned `None`, raise the "SSO login needed" error.
4. **Long-lived keys.** If the frozen credentials have no session token, raise `IdentityMismatch("profile <p> gives long-lived keys, not SSO role credentials")`.
5. **Return** a `Credentials` dataclass, never the botocore object.

`check_sso_identity` steps:
1. **Ask STS.** Call `get_caller_identity()`. Failure → `CredentialError` with the code only.
2. **Match the ARN.** `fullmatch` it against `^arn:aws:sts::(\d{12}):assumed-role/([^/]+)/.+$`.
3. **Check account and role.** The account must equal `auth.account_id`, and the role name must fullmatch `AWSReservedSSO_<re.escape(permission_set)>_[0-9a-f]{16}`.
4. **Refuse on mismatch.** Raise `IdentityMismatch`. The message names the role seen and the expected pattern and account. It never includes the session (user) name.

Must not: log or return the token or any credential value; read the token from anywhere but its
argument; write to `~/.aws`.

### 4.8 `uploader.py` (ported, with exception classes narrowed)

```python
CONTENT_TYPE = "text/html; charset=utf-8"
def upload(s3_client, body: bytes, bucket: str, key: str, cache_control: str) -> None: ...
```

- Always sends `IfNoneMatch="*"`, `ContentType` and `CacheControl`.
- `PreconditionFailed` or `ConditionalRequestConflict` → `OverwriteRefused`. Anything else → `UploadError` with `aws_error_code`.

### 4.9 `publisher.py`

```python
def publish(html_path, target: Target, *, token: str | None = None, job_id: str = "",
            sts_client=None, s3_client_factory=None, sso_loader=None, object_id=None) -> PublishResult: ...
```

Steps, in order:
1. **Check the login inputs.** `web_identity` needs a non-blank `token`. An `sso_profile` target must not be given one. Otherwise raise `InputError`.
2. **Check the name.** `safe_filename(path.name)` is called even when `include_filename_in_url` is false, so a non-`.html` name always fails. (This is an intentional tightening; today's app checks only when the filename is in the URL.)
3. **Read the file.** `stat` it. If it's larger than `target.max_bytes`, raise `InputError` before reading. Read the bytes: empty → `InputError`; `OSError` → `InputError`.
4. **Build the key** with `build_key(prefix, name, object_id or uuid4(), include_filename_in_url)`.
5. **Get credentials.**
   - `web_identity`: `web_identity_credentials(sts_client or unsigned_sts_client(region), role_arn, token.strip(), session_name(job_id))`.
   - `sso_profile`: `creds = (sso_loader or load_sso_credentials)(profile, region)`, then `check_sso_identity(sts_client or signed_sts_client(region, creds), auth)`.
6. **Upload** with `upload((s3_client_factory or s3_client)(region, creds), body, bucket, key, cache_control)`, then return `PublishResult(url, bucket, key, size, sha256)`. This step isn't reached if step 5 failed.

Must not: catch `PublishError`, print anything, or retry under a new key.

### 4.10 `cli.py`

```python
def parse_args(argv) -> argparse.Namespace: ...
def main(argv=None) -> int: ...
def entry() -> None: ...       # console script "publish-html": sys.exit(main())
```

- Flags: `--html` and `--config` (both required), `--token-file`, `--job-id` (default `""`), `--json`. The first four keep today's names, so `code.sh` changes only the command it runs.
- `--token-file` is required for `web_identity` and refused for `sso_profile` (`InputError`). The file is read only after the config is loaded.
- On success, prints the URL (or one JSON line with `--json`) on stdout and returns 0.
- On `PublishError`, prints `ERROR: <redact(err, token)>` on stderr and returns 1. On any other exception, prints `ERROR: unexpected <ClassName> (message not shown)` and returns 1. No traceback, ever.
- Calls `publisher.publish` through the module attribute (`from . import publisher`), so tests can monkeypatch it.

### 4.11 Terraform (`infra/terraform`, `infra/identity-center`)

| File | Responsibility |
|---|---|
| `shared.tf` | Delegated zone, WAF IP set and web ACL, response headers policy, the logs bucket (its policy allows both site buckets), DNAnexus OIDC provider |
| `modules/site/` | One site: bucket and its controls, lifecycle (`retention_days`), bucket policy (read only by its own distribution), OAC, ACM certificate, DNS validation, alias record, CloudFront distribution attached to the shared web ACL, IPv6 off |
| `sites.tf` | `module "dnanexus"` (east…, `cancer-igv`, `igv`, 100 days, `name = "eggd-publish-html"` so names don't change) and `module "claude_code"` (pages.east…, `binfx-claude-pages`, `claude`, 365 days) |
| `publishers.tf` | DNAnexus upload role: trust on the OIDC provider, `aud`, and `sub` patterns from `var.dnanexus_apps`; create-only `PutObject` on the DNAnexus site prefix |
| `moved.tf` | `moved {}` for every resource that moves into `module.dnanexus`, so the existing deployment is neither destroyed nor replaced |
| `identity-center/` | Permission set `claude-code-publish` (1 h session), create-only inline policy on the Claude Code site prefix, account assignments from a variable (pilot: one user) |

The Terraform must not change the DNAnexus site's names, comments, logging prefix or cache
behaviour. Any such change would show up as an in-place diff or a replacement in the plan.

## 5. Data model

```python
from dataclasses import dataclass
from typing import Union

@dataclass(frozen=True)
class WebIdentityAuth:          # publishing from DNAnexus jobs
    role_arn: str               # arn:aws:iam::<12 digits>:role/<name>
    audience: str               # aud claim; code.sh reads it from the config to request the token

@dataclass(frozen=True)
class SsoProfileAuth:           # publishing from Claude Code
    profile: str                # ~/.aws/config profile name, e.g. "claude-code-publish"
    account_id: str             # 12 digits
    permission_set: str         # role must be AWSReservedSSO_<permission_set>_<16 hex>

Auth = Union[WebIdentityAuth, SsoProfileAuth]

@dataclass(frozen=True)
class Target:
    auth: Auth
    region: str                 # "eu-west-2"
    bucket: str                 # no dots
    prefix: str                 # no leading/trailing slash
    domain: str                 # bare hostname
    cache_control: str          # "no-store" for both targets
    include_filename_in_url: bool
    max_bytes: int              # 1..209715200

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
    size: int                   # bytes uploaded
    sha256: str                 # hex digest of the uploaded body
```

## 6. Error handling

| Exception | Raised by | Cause | CLI output (exit 1) |
|---|---|---|---|
| `ConfigError` | `config.py` | Unreadable/invalid JSON, missing/unknown key, wrong type, placeholder, regex or range failure | `ERROR: config …` |
| `InputError` | `keys.py`, `publisher.py`, `cli.py` | Missing/empty/oversized file, non-`.html` name, token missing (DNAnexus) or given (Claude Code), token file unreadable | the message |
| `CredentialError` | `credentials.py` | STS refused (`AccessDenied`, `InvalidIdentityToken`, `ExpiredTokenException`), SSO login needed, profile missing | code only |
| `IdentityMismatch` | `credentials.py` | SSO credentials not from the expected account and permission set, or long-lived keys | role seen vs expected |
| `OverwriteRefused` | `uploader.py` | Key exists (`PreconditionFailed` / `ConditionalRequestConflict`) | `… already exists; refusing to overwrite it` |
| `UploadError` | `uploader.py` | Any other `PutObject` failure | code only |
| any other `Exception` | anywhere | A bug or unexpected library failure | class name only |

No AWS or botocore error *message* is ever shown, because a message could echo request data.

## 7. Testing strategy

Red/Green TDD on the working branch: write each module's tests, run them to see them fail, then
implement until they pass. The app's `tests/test_publish_html.py` is the regression baseline:
**every test in it is ported** (import paths and config shape change). The only expected changes
are the two intentional ones: the session-name fallback, and the `.html` name check (§4.9 step 2).

| Module | Mocked / stubbed |
|---|---|
| `config.py`, `keys.py`, `redact.py` | Nothing (tmp files) |
| `aws.py` | A `before-send` hook raises `ShortCircuit`, so no request leaves; hosts and headers are asserted |
| `credentials.py` | `botocore.stub.Stubber` on STS; a tmp `AWS_CONFIG_FILE`; `boto3.Session` monkeypatched to return fake credential objects |
| `uploader.py` | `Stubber` on S3; `before-send` capture for the wire headers |
| `publisher.py` | Stubbed STS and S3 clients; injected `sso_loader` |
| `cli.py` | `monkeypatch` on `publisher.publish` and the client factories; `capsys` |
| Terraform | `terraform test` with `mock_provider "aws"`; `validate`; checkov |

An autouse fixture deletes every `AWS_*` variable and points `AWS_CONFIG_FILE` and
`AWS_SHARED_CREDENTIALS_FILE` at missing files, so tests never use the developer's AWS login.

**v0.1 acceptance criteria**

- [ ] Every test ported from `eggd_publish_html/tests/test_publish_html.py` passes against the package (two documented changes only).
- [ ] DNAnexus path: exactly `RoleArn`, `RoleSessionName`, `WebIdentityToken`, `DurationSeconds=900` go to `sts.eu-west-2.amazonaws.com`, unsigned, even with `AWS_ENDPOINT_URL*` set.
- [ ] Claude Code path: credentials whose role isn't `AWSReservedSSO_claude-code-publish_<16 hex>` in `380277572095` are refused, and no `PutObject` is sent.
- [ ] Every `PutObject` on the wire carries `If-None-Match: *` and `Content-Type: text/html; charset=utf-8`.
- [ ] No stdout, stderr or exception text contains the token or a secret key.
- [ ] `publish-html --json` prints one JSON object with `url`, `bucket`, `key`, `size` and `sha256`.
- [ ] Line coverage of `src/publish_html` is at least 95%.
- [ ] `terraform plan` against the existing state shows **0 to destroy** and no replacement of DNAnexus-site resources (human, PR3).
- [ ] The Claude Code site has 365-day retention, the shared web ACL, IPv6 off, and a bucket policy that grants read only to its own distribution.
- [ ] `eggd_publish_html` on DNAnexus publishes a test page with the vendored wheel and outputs `url` / `published_file_name` as before (human, PR5).
- [ ] The skill publishes a non-patient page from Claude Code. Its URL opens on the hospital network and gets a 403 off it (human, PR6 pilot).

## 8. Limitations

1. **Create-only.** A page can't be corrected; a fix means a new URL.
2. **The URL is the only secret on the hospital network.** There is no per-user read access, and the audit records only the client IP (CloudFront logs).
3. **Saved copies can't be revoked.** `no-store` stops browser caching, but not "Save as".
4. **Take-down needs an admin:** an S3 delete plus a CloudFront invalidation (REFERENCE.md §8.1).
5. **The identity guard is in the tool, not in Claude Code.** Claude Code runs commands as the user and can read `~/.aws`. A raw `aws` command naming an admin profile is held back only by the skill's instruction (§9.4, §11.6).
6. **SSO token refresh may fail inside the Claude Code sandbox.** botocore writes refreshed tokens to `~/.aws/sso/cache/`, which the sandbox can't write. The skill then asks the user to run `! aws sso login --profile claude-code-publish`. To be confirmed in the pilot.
7. **IPv4 only**, as the app is today.
8. **S3 server access logs are best-effort.** A complete upload audit needs CloudTrail S3 data events (not in v0.1).
9. **No live data, comments or versions.** This isn't a full Artifacts replacement (§11.9).
10. **Shared DNAnexus prefix.** Every app in `var.dnanexus_apps` writes to the same prefix with the same role. Per-app prefixes are deferred.

## 9. Compliance and security alignment

### 9.1 DCB0129 — clinical risk management (manufacture)

- **Applicability.** `eggd_publish_html` publishes CNV viewer pages used in the clinical pathway. Its compliance assessment (`docs/compliance/261029_compliance_assessment.md` in the app repo) sets the classification, and this project doesn't change it. The library becomes part of that app, so it is manufactured under the same process. Publishing from Claude Code is not part of a clinical pathway and is out of DCB0129 scope.
- **Controls.**
  - Ported tests prove the behaviour is preserved.
  - The app installs a tagged wheel verified by SHA-256 (`install-verified-wheels`), so a library change reaches the clinical app only through a deliberate version bump and app release.
  - Every release gets a `CHANGELOG.md` entry.
  - PR1/PR2 separation lets reviewers check code and evidence independently.
- **Operator obligations.** Update the app's compliance assessment and hazard log to describe the vendored library and its version. Record the app release in the Documentation Vault (confluence-docs skill; DNAnexus release process).

### 9.2 DCB0160 — clinical risk management (deployment)

- **Applicability.** Deploying the app version into pipelines (eggd_conductor).
- **Controls.** Unchanged inputs, outputs, URL format and domain.
- **Operator obligations.** Run the PR5 DNAnexus test job before release, and update pipeline configs to the new app version.

### 9.3 UK GDPR, NHS DSPT and information governance

- **Applicability.** DNAnexus outputs contain sample-level clinical data (assessed for the app). Pages published from Claude Code could contain anything a user asks for.
- **Controls.**
  - Data stays in the trust's AWS account in eu-west-2, encrypted at rest (SSE-S3) and in transit (TLS 1.2+, `DenyInsecureTransport`).
  - Read access is limited to hospital egress IPs.
  - Lifecycle expiry: 100 days (DNAnexus) and 365 days (Claude Code).
  - The skill forbids patient-identifiable data and, for v0.1, any per-sample variant-level data, until IG answers §11.5.
  - The skill asks the user to confirm before every publish.
- **Operator obligations.** Get the IG ruling. Decide on a DPIA update for the Claude Code bucket. Run take-down on a wrong publish.

### 9.4 Security controls (NCSC Cloud Security Principles / CAF-aligned)

| Control | How |
|---|---|
| No long-lived credentials | Web identity (900 s) and SSO (1 h permission-set session); no IAM users or keys |
| Least privilege | Each identity: `s3:PutObject` on one prefix of one bucket, with `s3:if-none-match = *` |
| Integrity of published URLs | Create-only, enforced by IAM condition and client header; random UUID keys |
| Token handling | `0600` token file removed on exit; never in argv, env, logs or error text; regex redaction as a backstop |
| Endpoint pinning | Explicit regional endpoints; configured endpoint overrides ignored |
| Identity guard | `GetCallerIdentity` fullmatch check refuses non-publish identities on the Claude Code path |
| Network | WAF default-block with the hospital IPv4 set (`/24` or narrower, validated in Terraform); IPv6 off |
| Browser hardening | HSTS, `nosniff`, `X-Frame-Options: DENY`, `no-referrer`, `X-Robots-Tag: noindex` |
| Origin isolation | Claude Code pages on a separate hostname from clinical DNAnexus pages |
| Supply chain | Hashed CI lock files; SHA-256-verified wheels in the app; `pip-audit`, `bandit`, checkov in CI; actions pinned by SHA |
| Logging | CloudFront access logs (365 days); S3 server access logs (session name = job ID or SSO user) |

**Rollout gate.** Before the permission set is assigned to anyone but the pilot user, close
limitation 8.5 (§11.6).

## 10. Use cases

1. **Claude Code (primary):** a scientist asks Claude Code for an interactive Plotly summary of run QC. Claude builds one HTML file, checks it has no patient data, asks to publish, runs `publish-html`, and returns a link to paste into Slack or Jira.
2. **DNAnexus (primary):** an eggd_conductor run calls `eggd_publish_html` on each `*.igv.bars.html`, and the job outputs the URL for the report.
3. **DNAnexus (secondary):** a new workflow adds `eggd_publish_html` as a stage to publish its own HTML report.
4. **Developer:** someone publishes a test page from the command line with the same profile, to check the site.
5. **Not a use case:** a plan or write-up for discussion. That goes to Confluence.
6. **Not a use case:** a page that must change over time, a live dashboard, or readers outside the hospital network.

## 11. Open design questions

1. **Jira issue.** Is this DI-4174 (if its owner agrees) or a new DI issue? Placeholder `DI-XXXX`.
2. **Bucket name.** v0.1 assumes `binfx-claude-pages`.
3. **DI-4174 owner agreement.** Does the owner agree to: the app becoming a wrapper; the Terraform moving to `publish-html/infra/terraform` with the **same state key** (`eggd_publish_html/terraform.tfstate`); the `moved.tf` refactor; and the trust policy taking an app list? v0.1 assumes yes. Nothing is pushed to the app repo until agreed.
4. **Credential duration.** *Decided:* keep the explicit 900-second exchange (§3.1).
5. **IG ruling on variant data.** May pages published from Claude Code carry aggregated or per-sample variant data? v0.1: no.
6. **Separating the publish identity before team rollout.** Options: a separate `sso-session` holding only `claude-code-publish`; a separate OS user; or a managed rule that denies `aws` commands naming any other profile. v0.1 (pilot user only): instruction plus the tool's identity guard.
7. **Claude Code hostname.** *Decided:* `pages.east.genomics-resources.uk`, with its own distribution and certificate, in the existing zone, with the shared web ACL.
8. **Identity Center administration.** Who applies `infra/identity-center/`, and is it Terraform or by hand? v0.1 supplies the Terraform.
9. **Phase 2.** If comments and versions turn out to be needed, evaluate plannotator/artifact-server (self-hosted) rather than extending this tool.
10. **Library home.** *Decided:* new repo `eastgenomics/publish-html`.
11. **Generic naming of the DNAnexus site.** Should `cancer-igv` / `igv` be renamed? Not in v0.1, because renaming would replace the bucket and break existing URLs.

## 12. Worked examples (golden tests in `tests/test_publisher.py`)

**Claude Code, accepted.** File `depth-summary.html` (2,048 bytes); target `claude-code.json`
(REFERENCE.md §2.2); `object_id = 12345678-1234-4234-8234-123456789abc`; caller
`arn:aws:sts::380277572095:assumed-role/AWSReservedSSO_claude-code-publish_0a1b2c3d4e5f6789/user@example.org`.

```
PUT /claude/12345678-1234-4234-8234-123456789abc.html HTTP/1.1
Host: binfx-claude-pages.s3.eu-west-2.amazonaws.com
If-None-Match: *
Content-Type: text/html; charset=utf-8
Cache-Control: no-store
```

```json
{"url": "https://pages.east.genomics-resources.uk/claude/12345678-1234-4234-8234-123456789abc.html", "bucket": "binfx-claude-pages", "key": "claude/12345678-1234-4234-8234-123456789abc.html", "size": 2048, "sha256": "<64 hex>"}
```

**Claude Code, refused.** The same request where the caller is
`…:assumed-role/AWSReservedSSO_AdministratorAccess_0123456789abcdef/user@example.org`. stderr:
`ERROR: refusing to publish: credentials are for role AWSReservedSSO_AdministratorAccess_0123456789abcdef, expected AWSReservedSSO_claude-code-publish_<16 hex> in account 380277572095`.
The exit code is 1 and no `PutObject` is sent.

**DNAnexus, accepted.** Same `object_id`, target `dnanexus.json`, job `job-ABC123` → STS
receives `DurationSeconds=900` and `RoleSessionName=job-ABC123`. The URL is
`https://east.genomics-resources.uk/igv/12345678-1234-4234-8234-123456789abc.html`.
