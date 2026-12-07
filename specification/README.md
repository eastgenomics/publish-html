# publish-html — publish HTML pages to the hospital-network-only site, from Claude Code or from DNAnexus jobs

`publish-html` is a small Python library and command-line tool. It uploads one HTML file to a
private S3 bucket that CloudFront serves to the hospital network only, and returns the page's
URL. It supports two kinds of publisher through one tested code path:

1. **Publishing from Claude Code.** A person working in Claude Code publishes a static or
   interactive page (a chart, explainer or small tool) that they would otherwise have put in a
   Claude Artifact. They log in with their own IAM Identity Center (SSO) session.
2. **Publishing from DNAnexus jobs.** A DNAnexus job publishes an HTML output (today, the
   CNV/IGV viewer pages from `eggd_purple_plotter`). It logs in with its job identity token.
   The `eggd_publish_html` app is the standard way to do this from any workflow.

Before this project, the publishing code lived only inside `eggd_publish_html`. This project
moves it into a shared, versioned package with both login methods, shrinks the app to a thin
wrapper, and turns the AWS infrastructure into a reusable Terraform module with one site per
kind of publisher.

## What this tool does

When a publisher runs `publish-html --config <target>.json --html page.html`, the tool:

1. Loads and strictly validates the **target** config: bucket, prefix, domain, size limit and login method.
2. Checks the HTML file: it exists, isn't empty, is within the target's size limit and has a `.html` name.
3. Builds a new random key, `<prefix>/<uuid>.html`. Keys are never reused or chosen by the caller.
4. Gets short-lived AWS credentials for the target's login method:
   - **`web_identity`** (DNAnexus jobs): exchanges the job identity token for 15-minute role
     credentials, through a pinned and unsigned regional STS endpoint.
   - **`sso_profile`** (Claude Code / people): loads role credentials from the named Identity
     Center profile, then checks with `sts:GetCallerIdentity` that they belong to the expected
     account and permission set. Any other identity, such as an admin profile, is refused.
5. Uploads with `PutObject` and `If-None-Match: *`, so an existing object is never replaced.
   The IAM policies also refuse any upload without that header.
6. Prints the URL, or with `--json` a structured result, and exits 0. On any failure it prints
   one redacted line on stderr and exits 1.

## Status of this document set

These documents are the **complete design and build specification**. A fresh
agent session (or a human developer) should be able to open this directory, read
the files in order, and build a working, tested publish-html without needing the
original conversation.

Read in this order:

1. **README.md** (this file): orientation and quick start
2. **DESIGN.md**: architecture, the two publisher flows, modules, Terraform layout, security, compliance, limitations and open questions
3. **IMPLEMENTATION.md**: the review plan (four PRs: code, tests, Terraform, CI, then two follow-up PRs), and the test-first build with code for every module
4. **REFERENCE.md**: config schema, AWS operations, IAM policies, the AWS profile, network hosts, CLI, operational procedures and glossary

### Review structure

At the reviewers' request, the work is delivered as stacked pull requests, each of one kind:

| PR | Repository | Contents |
|---|---|---|
| PR1 | `eastgenomics/publish-html` (new) | Functional code: `pyproject.toml`, `src/publish_html/`, `targets/` |
| PR2 | `eastgenomics/publish-html` | Tests for that code: `tests/` |
| PR3 | `eastgenomics/publish-html` | AWS setup: `infra/` (Terraform for both sites, Identity Center permission set) |
| PR4 | `eastgenomics/publish-html` | CI: `.github/workflows/`, `ci/` lock files |
| PR5 | `eastgenomics/eggd_publish_html` | The app becomes a wrapper around the vendored wheel; its Terraform moves out |
| PR6 | `eastgenomics/eastgen-plugin` | The `publish-page` skill for publishing from Claude Code |

The code is still built test-first; the PRs are cut from the working branch by path
(IMPLEMENTATION.md §2).

## Project layout (target)

```
publish-html/
├── pyproject.toml                    # PR1: metadata, boto3 range, console script, ruff/pytest/coverage config
├── README.md                         # PR1: user-facing summary
├── CHANGELOG.md                      # PR1: one entry per tagged release (DNAnexus apps pin releases)
├── src/publish_html/                 # PR1
│   ├── __init__.py                   # __version__
│   ├── errors.py                     # PublishError hierarchy
│   ├── models.py                     # Target, WebIdentityAuth, SsoProfileAuth, Credentials, PublishResult
│   ├── config.py                     # load_config(): strict schema to Target
│   ├── keys.py                       # safe_filename, build_key, build_url (ported)
│   ├── redact.py                     # JWT_RE, redact() (ported)
│   ├── aws.py                        # pinned boto3 client factories, aws_error_code, network_hosts
│   ├── credentials.py                # web-identity exchange; SSO profile load and identity guard
│   ├── uploader.py                   # create-only PutObject (ported)
│   ├── publisher.py                  # publish(): the six-step orchestration
│   └── cli.py                        # argparse entry point, redacted error reporting
├── targets/                          # PR1: reference target configs
│   ├── dnanexus.json                 # web_identity -> s3://cancer-igv/igv/ (the app ships its own copy)
│   └── claude-code.json              # sso_profile -> s3://binfx-claude-pages/claude/ (the skill ships its own copy)
├── tests/                            # PR2
│   ├── conftest.py                   # autouse no-ambient-AWS fixture, html fixture
│   ├── helpers.py                    # constants, config writers, Stubber helpers
│   ├── test_models.py
│   ├── test_config.py
│   ├── test_keys_redact.py           # ported from eggd_publish_html
│   ├── test_aws.py                   # pinned hosts, endpoint overrides ignored, wire headers
│   ├── test_credentials.py           # web identity (ported) + SSO + identity guard
│   ├── test_uploader.py              # ported
│   ├── test_publisher.py             # both publishers end to end, golden worked examples
│   └── test_cli.py                   # ported redaction tests + SSO/JSON tests
├── infra/                            # PR3
│   ├── bootstrap-state-bucket.sh     # moved from eggd_publish_html
│   ├── check_tls_policy.py           # moved from eggd_publish_html
│   ├── terraform/                    # account 380277572095
│   │   ├── versions.tf               # providers, S3 backend (same state key as today)
│   │   ├── variables.tf
│   │   ├── shared.tf                 # zone, WAF, headers policy, logs bucket, DNAnexus OIDC provider
│   │   ├── sites.tf                  # module "dnanexus", module "claude_code"
│   │   ├── publishers.tf             # DNAnexus upload role (trust: list of allowed apps)
│   │   ├── moved.tf                  # moved {} blocks: existing resources keep their state
│   │   ├── outputs.tf
│   │   ├── modules/site/{main,variables,outputs}.tf
│   │   └── tests/{allowed_cidrs,sites}.tftest.hcl
│   └── identity-center/              # applied by the Identity Center administrator
│       └── {versions,variables,main}.tf   # permission set claude-code-publish + assignments
├── docs/operations.md                # PR3: login, take-down, adding an app or a user, WAF changes
├── ci/                               # PR4: hashed requirement lock files
└── .github/workflows/                # PR4: test.yml, terraform.yml, release.yml
```

## Quick start (once built)

1. Clone and install:
   ```bash
   git clone git@github.com:eastgenomics/publish-html.git && cd publish-html
   uv venv && uv pip install -e '.[dev]'
   ```
2. Run the tests (no AWS access needed; every AWS call is stubbed):
   ```bash
   uv run pytest
   ```
3. **Claude Code / people:** add the `claude-code-publish` profile to `~/.aws/config`
   (REFERENCE.md §4), log in, and publish:
   ```bash
   aws sso login --profile claude-code-publish
   uv run publish-html --config targets/claude-code.json --html ./depth-summary.html --json
   # {"url": "https://pages.east.genomics-resources.uk/claude/1f0c…e2.html", "key": "claude/1f0c…e2.html", …}
   ```
   In Claude Code, the `publish-page` skill runs this for you after asking.
4. **DNAnexus jobs:** add `eggd_publish_html` as a stage after the step that makes the HTML:
   ```bash
   dx run app-eggd_publish_html -ihtml_file=file-xxxx --brief
   # job output "url": https://east.genomics-resources.uk/igv/<uuid>.html
   ```
5. Open the URL from the hospital network. From anywhere else, the WAF blocks it with a 403.

## Target user

- **Team members using Claude Code** (bioinformaticians, clinical scientists) who want a chart,
  explainer or small interactive page that colleagues can open from the hospital network. With
  this tool it stays in the trust's AWS account rather than on claude.ai.
- **Pipeline developers** who need a DNAnexus job's HTML output viewable in a browser without
  downloading it. They add one app stage, and the app runs the same tested code as Claude Code.

## Non-goals

- **No editing, versioning or deleting of published pages.** Every publish creates a new URL.
  Take-down is an admin procedure (REFERENCE.md §8).
- **No comments, discussion or review threads.** Use Confluence for documents people discuss.
- **No multi-file sites.** One self-contained HTML file per publish. Pages may load libraries
  from public CDNs.
- **No listing, index page or search.** `/` returns 403.
- **No live data.** Pages are snapshots, with no connector queries or shared database.
- **No access from outside the hospital network** and no per-user login on the read side.
- **No patient-identifiable data from Claude Code** (DESIGN.md §9.3, open question §11.5).
  DNAnexus outputs are governed by their own app's assessment.
- **No long-lived AWS keys** anywhere.
- **No change to what `eggd_publish_html` does or outputs.** Same inputs, outputs, bucket,
  prefix, domain, retention, size limit and credential lifetime.
- **No general S3 tool.** The CLI can only `PutObject` a single `.html` file to a configured target.
- **No direct publishing from arbitrary DNAnexus apps.** Other apps use `eggd_publish_html` as a
  stage, or are added to the Terraform allow-list on purpose (REFERENCE.md §8.2).
