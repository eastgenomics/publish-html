# Site wiring: the Claude Code site, the unchanged DNAnexus site, and the DNAnexus trust list.
# Runs offline with mocked providers: terraform init -backend=false && terraform test
mock_provider "aws" {
  # Mocked values must still pass the provider's ARN/JSON validation at plan time.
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

  # The validation records use for_each over domain_validation_options, which a mock would
  # otherwise leave unknown at plan time.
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

# Each certificate gets a validation record for its own hostname.
override_resource {
  target          = module.claude_code.aws_acm_certificate.site
  override_during = plan
  values = {
    arn = "arn:aws:acm:us-east-1:123456789012:certificate/mock-claude-code"
    domain_validation_options = [{
      domain_name           = "pages.east.genomics-resources.uk"
      resource_record_name  = "_x.pages.east.genomics-resources.uk."
      resource_record_type  = "CNAME"
      resource_record_value = "_y.acm-validations.aws."
    }]
  }
}

variables {
  allowed_cidrs = ["192.0.2.0/24"]
  dnanexus_apps = ["eggd_publish_html", "eggd_other_app"]
}

run "claude_code_site" {
  command = plan

  assert {
    condition     = anytrue([for r in module.claude_code.lifecycle_rules : try(r.expiration[0].days, 0) == 365])
    error_message = "Claude Code pages must expire after 365 days"
  }
  assert {
    condition     = module.claude_code.web_acl_id == aws_wafv2_web_acl.site.arn
    error_message = "Claude Code distribution must use the shared web ACL"
  }
  assert {
    condition     = module.claude_code.ipv6_enabled == false
    error_message = "IPv6 must be off (the WAF allow-list is IPv4 only)"
  }
  assert {
    condition     = module.claude_code.fqdn == "pages.east.genomics-resources.uk"
    error_message = "unexpected Claude Code hostname"
  }
  assert {
    condition     = module.claude_code.validation_record_names == ["_x.pages.east.genomics-resources.uk."]
    error_message = "the Claude Code certificate must be validated by a record for its own hostname"
  }
}

run "dnanexus_site_unchanged" {
  command = plan

  assert {
    condition     = anytrue([for r in module.dnanexus.lifecycle_rules : try(r.expiration[0].days, 0) == 100])
    error_message = "DNAnexus pages must still expire after 100 days"
  }
  assert {
    condition     = module.dnanexus.fqdn == "east.genomics-resources.uk"
    error_message = "DNAnexus hostname must not change"
  }
  assert {
    condition     = module.dnanexus.bucket_name == "cancer-igv"
    error_message = "DNAnexus bucket must not change"
  }
}

run "dnanexus_trust_lists_every_app" {
  command = plan

  assert {
    condition = toset(flatten([
      for s in data.aws_iam_policy_document.dnanexus_trust.statement : [
        for c in s.condition : c.values if c.variable == "job-oidc.dnanexus.com:sub"
      ]
      ])) == toset([
      "app_name;eggd_publish_html;project_id;project-*",
      "app_name;eggd_other_app;project_id;project-*",
    ])
    error_message = "trust policy must allow exactly the apps in var.dnanexus_apps"
  }
  assert {
    condition = length(data.aws_iam_policy_document.dnanexus_upload.statement) > 0 && alltrue([
      for s in data.aws_iam_policy_document.dnanexus_upload.statement :
      anytrue([for c in s.condition : c.variable == "s3:if-none-match" && contains(c.values, "*")])
    ])
    error_message = "DNAnexus upload must be create-only"
  }
}
