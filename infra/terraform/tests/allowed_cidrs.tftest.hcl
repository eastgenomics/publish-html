# Variable validation for the WAF allow-list. Runs offline with mocked providers:
#   terraform init -backend=false && terraform test
# The example ranges are RFC 5737 documentation addresses: the real hospital CIDRs are kept only
# in the gitignored terraform.tfvars, because this repository is public.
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

variables {
  allowed_cidrs = ["192.0.2.80/32", "198.51.100.128/26"]
}

run "accepts_hospital_style_ranges" {
  command = plan
}

run "accepts_a_slash_24" {
  command = plan
  variables {
    allowed_cidrs = ["10.0.0.0/24"]
  }
}

run "rejects_broader_than_slash_24" {
  command = plan
  variables {
    allowed_cidrs = ["10.0.0.0/23"]
  }
  expect_failures = [var.allowed_cidrs]
}

run "rejects_everything" {
  command = plan
  variables {
    allowed_cidrs = ["0.0.0.0/0"]
  }
  expect_failures = [var.allowed_cidrs]
}

run "rejects_ipv6" {
  command = plan
  variables {
    allowed_cidrs = ["2001:db8::/48"]
  }
  expect_failures = [var.allowed_cidrs]
}

run "rejects_a_bare_address" {
  command = plan
  variables {
    allowed_cidrs = ["192.0.2.80"]
  }
  expect_failures = [var.allowed_cidrs]
}

run "rejects_an_invalid_address" {
  command = plan
  variables {
    allowed_cidrs = ["300.1.1.1/32"]
  }
  expect_failures = [var.allowed_cidrs]
}

run "rejects_an_empty_list" {
  command = plan
  variables {
    allowed_cidrs = []
  }
  expect_failures = [var.allowed_cidrs]
}
