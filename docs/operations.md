# publish-html — operations

Procedures for the two sites and their publishers. AWS changes are made by a person with the
right access; nothing here runs in CI. Unset static keys first so the named profile is used:

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
```

| Root | Account | State |
|---|---|---|
| `infra/terraform` | 380277572095 | `s3://binfx-terraform-state-380277572095/eggd_publish_html/terraform.tfstate` (unchanged from `eggd_publish_html`) |
| `infra/identity-center` | the Identity Center administrator's account | `publish-html/identity-center.tfstate`; bucket and region given at `terraform init -backend-config=...` |

## 0. Plan and apply `infra/terraform`

```bash
cd infra/terraform
[ -e terraform.tfvars ] || cp terraform.tfvars.example terraform.tfvars   # never overwrite
terraform init
terraform plan -out=publish.tfplan
```

The first plan after moving from `eggd_publish_html` must read `… to add, … to change, 0 to
destroy`, with no `must be replaced`. The `moved {}` blocks in `moved.tf` carry the DNAnexus site
into `module.dnanexus`. If the plan shows any destroy or replacement of a DNAnexus-site resource,
stop and fix `moved.tf`; never apply it. The Claude Code site's certificate waits for DNS
validation in the existing delegated zone `east.genomics-resources.uk`, so no new delegation is
needed.

## 1. Take down a page

```bash
aws s3api delete-object --bucket <bucket> --key <prefix>/<uuid>.html --profile <admin-profile>
aws cloudfront create-invalidation --distribution-id <id> --paths "/<prefix>/<uuid>.html" --profile <admin-profile>
```
Record the take-down (who, what, why) on the Jira issue. Copies users have saved can't be recalled.

## 2. Allow another DNAnexus app to publish

1. Prefer adding `eggd_publish_html` as a stage in the workflow, which needs no change here.
2. If the app must publish itself, it needs a reviewed PR that adds its bare name to `dnanexus_apps` in `terraform.tfvars`. The app vendors the same wheel and config, and requests its token with `--aud eggd-publish-html --subject_claims app_name --subject_claims project_id`. Note that it then shares the prefix (specification/DESIGN.md limitation 8.10).

## 3. Give a person access to publish from Claude Code

Add their user (pilot) or group (rollout) to `assignments` in `infra/identity-center`, and apply.
Rollout to anyone beyond the pilot user waits for specification/DESIGN.md §11.6.

## 4. Change the hospital IP allow-list

Edit `allowed_cidrs` in `infra/terraform/terraform.tfvars` (each `/24` or narrower, IPv4), then
plan and apply. Both sites change together, because they share the web ACL.

## 5. Release a new library version

Update `version` in `pyproject.toml` and `CHANGELOG.md`, merge, tag `vX.Y.Z`, and let the release
workflow publish the wheel. Then update the skill's install line, and vendor the wheel in the
app with a normal app release (DCB0129 change control).
