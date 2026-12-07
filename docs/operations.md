# publish-html — operations

Procedures for the two sites and their publishers. AWS changes are made by a person with the
right access; nothing here runs in CI.

| Root | Account | Applied by | State |
|---|---|---|---|
| `infra/terraform` | 380277572095, profile `binfx-web-admin` | the team | `s3://binfx-terraform-state-380277572095/eggd_publish_html/terraform.tfstate` (unchanged from `eggd_publish_html`) |
| `infra/identity-center` | the account that administers IAM Identity Center (the organization's management account, or its delegated administrator), **not** 380277572095 | the Identity Center administrator | `publish-html/identity-center.tfstate`, in a state bucket of that account, given at `terraform init` |

Every command below runs in a shell where static keys can't override the named profile:

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE=binfx-web-admin   # infra/terraform only; see §3 for infra/identity-center
aws sso login --profile "$AWS_PROFILE"
```

What is tracked, and what is local:

| Setting | Where | Why |
|---|---|---|
| `dnanexus_apps` (who can publish to the DNAnexus site) | the `default` in `infra/terraform/variables.tf`, changed only by a reviewed PR | It is the trust policy; every apply must use the reviewed value |
| `allowed_cidrs` (hospital egress) | `infra/terraform/terraform.tfvars`, gitignored | Not published in this public repository |
| `assignments` (who can publish from Claude Code) | `infra/identity-center/terraform.tfvars`, gitignored | Identity Center user and group IDs are not published; record each change on the Jira issue |

`terraform.tfvars` must never set `dnanexus_apps`: a local value there would silently override the
reviewed default.

## 0. Plan and apply `infra/terraform`

**Step 1, on a fresh checkout only:** create `terraform.tfvars` from the example (never overwrite
an existing one), and replace the example `allowed_cidrs` with the hospital egress CIDRs. They
are the same values as the live web ACL: ask the team, or read the WAF IP set
`eggd-publish-html-hospital-egress` (CLOUDFRONT scope, us-east-1).

```bash
cd infra/terraform
[ -e terraform.tfvars ] || cp terraform.tfvars.example terraform.tfvars
"${EDITOR:-nano}" terraform.tfvars
```

**Step 2, every time:** check, init and plan from `infra/terraform`, in one block that stops at the
first problem. The checks before the plan refuse any local setting of `dnanexus_apps` (in a
tfvars file of either format, the environment, or `TF_CLI_ARGS*`). The check after it confirms
that the saved plan's `dnanexus_apps` is the reviewed default, which Terraform records in the
plan itself.

```bash
cd "$(git rev-parse --show-toplevel)/infra/terraform"
(
  set -euo pipefail
  if grep -q 'x\.x\.x\.x' terraform.tfvars; then
    echo "STOP: allowed_cidrs still has the example values" >&2; exit 1
  fi
  if grep -qs 'dnanexus_apps' ./*.tfvars ./*.tfvars.json \
     || env | grep -q '^TF_VAR_dnanexus_apps=' \
     || env | grep -q '^TF_CLI_ARGS'; then
    echo "STOP: dnanexus_apps or TF_CLI_ARGS is set locally; remove it and use the reviewed default" >&2
    exit 1
  fi
  terraform init -input=false
  terraform plan -input=false -out=publish.tfplan
  terraform show -json publish.tfplan | python3 -c '
import json, sys
plan = json.load(sys.stdin)
planned = plan["variables"]["dnanexus_apps"]["value"]
default = plan["configuration"]["root_module"]["variables"]["dnanexus_apps"]["default"]
if planned != default:
    sys.exit(f"STOP: the plan uses dnanexus_apps {planned}; the reviewed default is {default}")
print("dnanexus_apps in the plan is the reviewed default:", planned)'
)
```

The first plan after moving from `eggd_publish_html` must read `… to add, … to change, 0 to
destroy`, with no `must be replaced`. The `moved {}` blocks in `moved.tf` carry the DNAnexus site
into `module.dnanexus`. If the plan shows any destroy or replacement of a DNAnexus-site resource,
stop and fix `moved.tf`; never apply it. Expected in-place changes: the `Repo` tag, the IAM role
description, and the logs bucket policy (a second source bucket). The Claude Code site's
certificate is validated in the existing delegated zone `east.genomics-resources.uk`, so no new
delegation is needed.

Apply only the reviewed plan file: `terraform apply publish.tfplan`.

## 1. Take down a page

Set the three values first, then run the two commands as they are. From the repository root,
for a DNAnexus page:

```bash
BUCKET=cancer-igv
KEY="igv/PUT-THE-UUID-HERE.html"   # the URL path, without the leading slash
DISTRIBUTION_ID=$(terraform -chdir=infra/terraform output -raw cloudfront_distribution_id)

aws s3api delete-object --bucket "$BUCKET" --key "$KEY"
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths "/$KEY"
```

For a Claude Code page use `BUCKET=binfx-claude-pages`, `KEY="claude/PUT-THE-UUID-HERE.html"` and the
`claude_code_cloudfront_distribution_id` output. Record the take-down (who, what, why) on the Jira issue. Copies users have saved can't be recalled.

## 2. Allow another DNAnexus app to publish

1. Prefer adding `eggd_publish_html` as a stage in the workflow, which needs no change here.
2. If the app must publish itself, open a PR that adds its bare name to the `dnanexus_apps`
   default in `infra/terraform/variables.tf`, then plan and apply (§0) after it is merged.
   - Add only an app that **already exists** and whose developers are `org-emee_1`. DNAnexus app
     names are global: a name nobody has created yet could be created by anyone, and its jobs
     would then be able to publish.
   - The app vendors the same wheel and config, and requests its token with
     `--aud eggd-publish-html --subject_claims app_name --subject_claims project_id`.
   - It then shares the prefix with every other listed app (specification/DESIGN.md limitation 8.10).

## 3. Give a person access to publish from Claude Code

The Identity Center administrator does this, in the Identity Center administration account
(not 380277572095), with their own profile for that account. Set the three values first:

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE="PUT-THE-ADMINISTRATOR-PROFILE-HERE"   # not binfx-web-admin
STATE_BUCKET="PUT-THE-STATE-BUCKET-HERE"                  # in the administration account
STATE_REGION="eu-west-2"
aws sso login --profile "$AWS_PROFILE"

cd infra/identity-center
[ -e terraform.tfvars ] || cp terraform.tfvars.example terraform.tfvars
"${EDITOR:-nano}" terraform.tfvars                         # set assignments
terraform init -input=false -backend-config="bucket=$STATE_BUCKET" -backend-config="region=$STATE_REGION"
terraform plan -input=false -out=identity.tfplan
terraform apply identity.tfplan
```

Add the user (pilot) or group (rollout) to `assignments`. Rollout to anyone beyond the pilot
user waits for specification/DESIGN.md §11.6.

## 4. Change the hospital IP allow-list

Edit `allowed_cidrs` in `infra/terraform/terraform.tfvars` (each `/24` or narrower, IPv4), then
plan and apply (§0). Both sites change together, because they share the web ACL.

## 5. Release a new library version

Update `version` in `pyproject.toml` and `CHANGELOG.md`, merge, tag `vX.Y.Z`, and let the release
workflow publish the wheel. Then update the skill's install line, and vendor the wheel in the
app with a normal app release (DCB0129 change control).
