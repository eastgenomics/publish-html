# publish-html

Publish one HTML file to the hospital-network-only site and get its URL. One tested code path
serves two kinds of publisher:

- **Claude Code / people:** log in with an IAM Identity Center (SSO) profile (`sso_profile`).
- **DNAnexus jobs:** log in with the job identity token (`web_identity`), normally through the
  `eggd_publish_html` app.

Each publish uploads one object with `PutObject` and `If-None-Match: *`, so an existing object is
never replaced, and prints its URL. With the shipped targets the key is `<prefix>/<uuid>.html`
and the URL `https://<domain>/<prefix>/<uuid>.html`. A target with `include_filename_in_url: true`
uses `<prefix>/<uuid>/<file name>` instead. Pages are
served by CloudFront to the hospital network only.

The design and build specification is in [`specification/`](specification/README.md).

## Install and test

```bash
uv venv && uv pip install -e '.[dev]'
uv run pytest        # offline: AWS calls are stubbed, and a request that reaches the network layer fails the test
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

Exit 0 prints the URL (or JSON) on stdout. A failed publish prints one redacted `ERROR: …` line
on stderr and exits 1. Missing or unknown flags are reported by argparse instead (usage text, exit 2).
Tokens, credentials and AWS error messages are never printed.

## Safety properties

- Create-only uploads. The CLI always uses a new random UUID in the key and has no flag to choose
  one. (The library's `publish()` takes an `object_id` so that tests can fix the UUID; it must be a
  UUID.)
- DNAnexus credentials last 900 seconds, through an unsigned, pinned regional STS endpoint.
- The SSO path refuses any identity other than the target's permission set in the target's account.
- Every AWS client uses its regional AWS endpoint, and configured endpoint overrides
  (`AWS_ENDPOINT_URL*`, `endpoint_url` in the AWS config) are ignored. That includes the clients
  botocore creates itself to fetch SSO role credentials and refresh the SSO token.

## Layout

`src/publish_html/` the package; `targets/` reference target configs; `tests/` offline tests.
