# The shipped target configs (../../targets/*.json) must match what this Terraform creates. The
# app and the Claude Code skill ship copies of these files, so a mismatch would break publishing.
# Replaces eggd_publish_html's test_config_matches_terraform. Offline, mocked providers.
mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
  mock_resource "aws_s3_bucket" {
    override_during = plan
    defaults        = { arn = "arn:aws:s3:::mock-bucket" }
  }
  mock_resource "aws_cloudfront_distribution" {
    override_during = plan
    defaults        = { arn = "arn:aws:cloudfront::123456789012:distribution/EMOCK" }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    override_during = plan
    defaults        = { arn = "arn:aws:iam::123456789012:oidc-provider/job-oidc.dnanexus.com" }
  }
}

mock_provider "aws" {
  alias = "us_east_1"
  mock_resource "aws_wafv2_web_acl" {
    override_during = plan
    defaults        = { arn = "arn:aws:wafv2:us-east-1:123456789012:global/webacl/mock/1" }
  }
  mock_resource "aws_wafv2_ip_set" {
    override_during = plan
    defaults        = { arn = "arn:aws:wafv2:us-east-1:123456789012:global/ipset/mock/1" }
  }
  mock_resource "aws_acm_certificate" {
    override_during = plan
    defaults = {
      arn = "arn:aws:acm:us-east-1:123456789012:certificate/mock"
      domain_validation_options = [{
        domain_name           = "east.genomics-resources.uk"
        resource_record_name  = "_x.east.genomics-resources.uk."
        resource_record_type  = "CNAME"
        resource_record_value = "_y.acm-validations.aws."
      }]
    }
  }
}

# Real-looking values where an assertion compares them with the target, and a distinctive
# document for the upload policy, so the attachment check can tell it from any other document.
override_data {
  target = data.aws_iam_policy_document.dnanexus_upload
  values = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"MockDnanexusUpload\",\"Effect\":\"Allow\",\"Action\":\"s3:PutObject\",\"Resource\":\"*\"}]}" }
}
override_resource {
  target          = module.dnanexus.aws_s3_bucket.site
  override_during = plan
  values          = { arn = "arn:aws:s3:::cancer-igv" }
}
override_resource {
  target          = aws_iam_role.upload
  override_during = plan
  values          = { id = "eggd-publish-html", arn = "arn:aws:iam::380277572095:role/eggd-publish-html" }
}

variables {
  allowed_cidrs = ["192.0.2.0/24"]
}

run "dnanexus_target_matches" {
  command = plan

  variables {
    target = jsondecode(file("../../targets/dnanexus.json"))
  }

  assert {
    condition     = var.target.auth.role_arn == "arn:aws:iam::${var.aws_account_id}:role/${aws_iam_role.upload.name}"
    error_message = "targets/dnanexus.json role_arn must be the upload role"
  }
  assert {
    condition     = var.target.auth.audience == var.audience && contains(aws_iam_openid_connect_provider.dnanexus[0].client_id_list, var.target.auth.audience)
    error_message = "targets/dnanexus.json audience must be the OIDC provider's audience"
  }
  assert {
    condition = (var.target.region == var.aws_region && var.target.bucket == module.dnanexus.bucket_name
    && var.target.prefix == var.prefix && var.target.domain == module.dnanexus.fqdn)
    error_message = "targets/dnanexus.json region, bucket, prefix and domain must match the DNAnexus site"
  }
  assert {
    condition     = aws_iam_role.upload.arn == var.target.auth.role_arn
    error_message = "targets/dnanexus.json role_arn must be the upload role's ARN"
  }
  assert {
    condition = (length(data.aws_iam_policy_document.dnanexus_upload.statement) == 1 && alltrue([
      for s in data.aws_iam_policy_document.dnanexus_upload.statement :
      s.effect == "Allow" && toset(s.actions) == toset(["s3:PutObject"])
      && toset(s.resources) == toset(["arn:aws:s3:::${var.target.bucket}/${var.target.prefix}/*"])
    ]))
    error_message = "the upload role may only PutObject under the target's bucket and prefix"
  }
  assert {
    condition     = aws_iam_role_policy.upload.role == aws_iam_role.upload.id && strcontains(aws_iam_role_policy.upload.policy, "MockDnanexusUpload")
    error_message = "the upload policy must be attached to the upload role"
  }
}

run "claude_code_target_matches" {
  command = plan

  variables {
    target = jsondecode(file("../../targets/claude-code.json"))
  }

  assert {
    condition = (var.target.region == var.aws_region && var.target.bucket == module.claude_code.bucket_name
    && var.target.prefix == var.claude_code_prefix && var.target.domain == module.claude_code.fqdn)
    error_message = "targets/claude-code.json region, bucket, prefix and domain must match the Claude Code site"
  }
  assert {
    condition     = var.target.auth.account_id == var.aws_account_id
    error_message = "targets/claude-code.json account_id must be the account that holds the site"
  }
}
