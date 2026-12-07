# publish-html

Publish one HTML file to the hospital-network-only site and get its URL. One tested code path
serves two kinds of publisher:

- **Claude Code / people:** log in with an IAM Identity Center (SSO) profile (`sso_profile`).
- **DNAnexus jobs:** log in with the job identity token (`web_identity`), normally through the
  `eggd_publish_html` app.

Each publish uploads `<prefix>/<uuid>.html` with `PutObject` and `If-None-Match: *`, so an
existing object is never replaced, and prints `https://<domain>/<prefix>/<uuid>.html`. Pages are
served by CloudFront to the hospital network only.

The design and build specification is in [`specification/`](specification/README.md).

## Install and test

```bash
uv venv && uv pip install -e '.[dev]'
uv run pytest        # offline: every AWS call is stubbed
```

## Use

```bash
# Claude Code / people (see specification/REFERENCE.md §4 for the ~/.aws/config profile)
aws sso login --profile claude-code-publish
uv run publish-html --config targets/claude-code.json --html ./page.html --json

# DNAnexus job (token file is mode 0600 and removed by the caller)
publish-html --config targets/dnanexus.json --html page.html --token-file "$TOKEN_FILE" --job-id "$DX_JOB_ID"
```

```
publish-html --html FILE --config FILE [--token-file FILE] [--job-id ID] [--json]
```

| Flag | Meaning |
|---|---|
| `--html` | HTML file to publish (name must end `.html`) |
| `--config` | Target config JSON (`targets/*.json`) |
| `--token-file` | DNAnexus job identity token; only for `web_identity` targets |
| `--job-id` | DNAnexus job ID, used as the STS session name |
| `--json` | Print `{"url","bucket","key","size","sha256"}` instead of the bare URL |

Exit 0 prints the URL (or JSON) on stdout. Any failure prints one redacted `ERROR: …` line on
stderr and exits 1. Tokens, credentials and AWS error messages are never printed.

## Safety properties

- Create-only uploads; keys are random UUIDs and cannot be chosen by the caller.
- DNAnexus credentials last 900 seconds, through an unsigned, pinned regional STS endpoint.
- The SSO path refuses any identity other than the target's permission set in the target's account.
- Every AWS client uses an explicit regional endpoint; configured endpoint overrides are ignored.

## Layout

`src/publish_html/` the package; `targets/` reference target configs; `tests/` offline tests.
