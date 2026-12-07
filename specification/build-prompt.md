# Build prompt — publish-html

You are building **publish-html**, a Python library and CLI that publishes one HTML file to the
hospital-network-only site, for two publishers: **Claude Code** (IAM Identity Center SSO
profile) and **DNAnexus jobs** (job identity token). You will also prepare the Terraform, CI, and
two follow-up changes in other repositories. The complete specification is in
`specification/` in this repository.

## Read first

Read all four documents **in full, in this order**, before writing any code:

1. `specification/README.md`
2. `specification/DESIGN.md`
3. `specification/IMPLEMENTATION.md`
4. `specification/REFERENCE.md`

Then read the code you are porting, from `eastgenomics/eggd_publish_html` on branch
`DI-4174_aws_config_terraform`:
- `resources/home/dnanexus/publish_html/publish_html.py`
- `tests/test_publish_html.py`
- `src/code.sh`
- `dxapp.json`
- `infra/terraform/*.tf`

Read private files with
`gh api "repos/eastgenomics/eggd_publish_html/contents/<path>?ref=DI-4174_aws_config_terraform" -H "Accept: application/vnd.github.raw"`,
run as a single plain command.

## Build rules

- **Test-first, every milestone.** Write the tests, run them and confirm they fail (Red), then
  implement until they pass (Green). Commit the tests and the code as separate commits:
  `test(Mn): …` then `feat(Mn): …`.
- **Work on one branch, `dev`.** Don't open PRs until M1–M11 are green. Then cut the four
  stacked PRs **by path**, exactly as in IMPLEMENTATION.md §2.3: PR1 code, PR2 tests, PR3
  Terraform, PR4 CI. `git diff --stat dev pr4-ci` must be empty.
- **Port, don't rewrite.** Every test in `eggd_publish_html/tests/test_publish_html.py` must have
  a ported counterpart that passes. Only two behaviours change on purpose (session-name
  fallback; `.html` check always on). Name them in the commit message and CHANGELOG.
- **No AI attribution** in commits, PR bodies, code or documents. No `Co-Authored-By` lines.
- **Commit and push only what's asked.** Run each `gh` and `git push` as its own plain Bash call
  (no `cd &&`, pipes or redirects), from the repo directory. Pass PR bodies with `--body-file`.
- **Every PR body links the Jira issue** (DESIGN.md §11.1; use the issue the user gives you).
- **Never use real AWS or DNAnexus credentials.** All tests are offline. Hand the human gates to the user.

## Milestones and verification

| M | PR | Verification command (must pass before moving on) |
|---|---|---|
| M1 | PR1/PR2 | `uv run pytest tests/test_models.py` |
| M2 | PR1/PR2 | `uv run pytest tests/test_config.py` |
| M3 | PR1/PR2 | `uv run pytest tests/test_keys_redact.py` |
| M4 | PR1/PR2 | `uv run pytest tests/test_aws.py` |
| M5 | PR1/PR2 | `uv run pytest tests/test_credentials.py -k web` |
| M6 | PR1/PR2 | `uv run pytest tests/test_credentials.py` |
| M7 | PR1/PR2 | `uv run pytest tests/test_uploader.py` |
| M8 | PR1/PR2 | `uv run pytest tests/test_publisher.py` |
| M9 | PR1/PR2 | `uv run pytest --cov --cov-fail-under=95 && uv run ruff check src tests && uv run bandit -q -r src` |
| M10 | PR3 | `for d in infra/terraform infra/identity-center; do terraform -chdir=$d fmt -check -recursive && terraform -chdir=$d init -backend=false -input=false && terraform -chdir=$d validate || exit 1; done; terraform -chdir=infra/terraform test && checkov -d infra --quiet --compact` |
| M11 | PR4 | `gh pr checks <PR4 number>`: `test` (3.10, 3.12) and `terraform` pass |
| M12 | PR5 (eggd_publish_html) | app repo `python -m pytest -q`, then the human runs a DNAnexus test job |
| M13 | PR6 (eastgen-plugin) | plugin skill checks pass; `diff` of the two `claude-code.json` copies is empty; the human runs the pilot checklist |

### Milestone-specific rules

- **M10 human gate:** you can't run `terraform plan` against the real state. Ask the user to run
  it and paste the summary. It must say `0 to destroy`, with no `must be replaced`. If it
  doesn't, add or fix `moved {}` blocks. Never accept a replacement of a DNAnexus-site resource.
- **M11:** pin every GitHub Action to a full commit SHA, with the tag in a comment. No workflow
  gets AWS credentials. Tagging `v0.1.0` is done by the user after PR4 merges.
- **M12** waits for the user to confirm the DI-4174 owner has agreed (DESIGN.md §11.3). Don't push
  to `eggd_publish_html` before that.
- **M13** pilot steps are done by the user. You prepare the skill and the checklist only.

## Invariants (hold these throughout; each has a check)

### Tokens and credentials never reach output

The DNAnexus token, and any `SecretAccessKey` or `SessionToken`, must never appear in stdout,
stderr, exception messages, `repr()` or logs. The token is read only from `--token-file`.
```bash
uv run pytest tests/test_cli.py -k "redact or leak or unexpected" tests/test_models.py -k repr
grep -rnE 'print\(.*(token|secret|credential)' src && echo FAIL || echo ok
grep -rnE 'getenv|environ' src && echo FAIL || echo ok   # no env-var token or config paths
```

### AWS error messages are never shown

Only codes, HTTP statuses and class names. Never `str(err)` from botocore.
```bash
grep -rn 'str(err)\|{err}' src/publish_html/{aws,credentials,uploader}.py && echo FAIL || echo ok
uv run pytest -k "code_only or message"
```
(`config.py`, `publisher.py` and `cli.py` may format `OSError`/`ValueError` from local file
reads, and nothing else.)

### Endpoints are pinned

Every boto3 client is built in `aws.py`, with an explicit regional `endpoint_url` and
`ignore_configured_endpoint_urls=True` (from `client_options()`, fresh per client). No other module calls `boto3.client` or uses a
session's clients.
```bash
grep -rn 'boto3.client' src | grep -v 'src/publish_html/aws.py' && echo FAIL || echo ok
grep -rn '\.client(' src/publish_html/credentials.py && echo FAIL || echo ok
uv run pytest tests/test_aws.py -k overrides
```

### Create-only on every upload

`put_object` is called in exactly one place, always with `IfNoneMatch="*"`. Both IAM policies
require `s3:if-none-match = *`.
```bash
test "$(grep -rn 'put_object(' src | wc -l)" -eq 1 && grep -n 'IfNoneMatch="\*"' src/publish_html/uploader.py
uv run pytest tests/test_uploader.py -k wire
grep -c '"s3:if-none-match"' infra/terraform/publishers.tf infra/identity-center/main.tf
```

### DNAnexus credentials are exactly 900 seconds via the explicit exchange

No use of `AWS_WEB_IDENTITY_TOKEN_FILE` or `AWS_ROLE_ARN`. `DurationSeconds=900` is asserted
by Stubber `expected_params`.
```bash
grep -rn 'AWS_WEB_IDENTITY_TOKEN_FILE\|AWS_ROLE_ARN' src && echo FAIL || echo ok
uv run pytest -k "web_assume_role_success or sts_failure_without_leaking"
```

### The SSO path refuses any identity but the publish permission set

`check_sso_identity` runs before any S3 client is created, and uses `fullmatch` on the account
and on `AWSReservedSSO_<permission_set>_[0-9a-f]{16}`.
```bash
uv run pytest tests/test_credentials.py -k identity_refused tests/test_publisher.py -k admin_refused
grep -n 'fullmatch' src/publish_html/credentials.py
```

### Keys are random UUIDs, never caller-chosen

`publish()` passes `object_id or uuid.uuid4()`. The CLI has no flag to set a key or object ID.
```bash
grep -n 'add_argument' src/publish_html/cli.py | grep -iE 'key|object' && echo FAIL || echo ok
uv run pytest -k "new_uuid_each_time or rejects_non_uuid"
```

### The DNAnexus site is not replaced

Names, comments, buckets, prefixes and the logging prefix of the DNAnexus site stay as they
are. Every moved resource has a `moved {}` block, and the backend state key is unchanged.
```bash
grep -c '^moved {' infra/terraform/moved.tf          # 13
grep -n 'eggd_publish_html/terraform.tfstate' infra/terraform/versions.tf
terraform -chdir=infra/terraform test -filter=tests/sites.tftest.hcl
```

### Tests never touch the developer's AWS environment

The autouse fixture clears `AWS_*` and points `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE`
and `HOME` at a tmp dir.
```bash
grep -n 'def no_ambient_aws' -A8 tests/conftest.py
AWS_PROFILE=does-not-exist uv run pytest -q
```

### Each PR holds only its own paths

```bash
git diff --name-only origin/main pr1-code | grep -vE '^(pyproject.toml|README.md|CHANGELOG.md|.gitignore|src/|targets/)' && echo FAIL || echo ok
git diff --name-only pr1-code pr2-tests | grep -v '^tests/' && echo FAIL || echo ok
git diff --name-only pr2-tests pr3-infra | grep -vE '^(infra/|docs/operations.md)' && echo FAIL || echo ok
git diff --name-only pr3-infra pr4-ci | grep -vE '^(\.github/|ci/)' && echo FAIL || echo ok
```

## Start

1. Show the current file tree (`git ls-files`) and the contents of `specification/README.md`'s
   layout section, and confirm the repo is `eastgenomics/publish-html` with only `specification/`
   on `main`.
2. Fetch and show the five `eggd_publish_html` files listed above.
3. Ask the user for the Jira issue key if it isn't already in the conversation.
4. Create `dev`, write `pyproject.toml`, `.gitignore`, `tests/conftest.py` and `tests/helpers.py`,
   and start **M1**: Red, then Green, then verify. Proceed milestone by milestone, reporting each
   verification result before starting the next.
