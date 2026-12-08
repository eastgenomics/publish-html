terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source = "hashicorp/aws"
      # >= 5.81: thumbprint_list on aws_iam_openid_connect_provider is optional
      version = ">= 5.81, < 7.0"
    }
  }

  # Shared state bucket for account 380277572095, created by ../bootstrap-state-bucket.sh.
  # Native S3 locking (use_lockfile) needs Terraform >= 1.10; no DynamoDB table.
  backend "s3" {
    bucket              = "binfx-terraform-state-380277572095"
    key                 = "eggd_publish_html/terraform.tfstate"
    region              = "eu-west-2"
    encrypt             = true
    use_lockfile        = true
    allowed_account_ids = ["380277572095"]
  }
}

locals {
  tags = {
    Project   = "eggd_publish_html"
    Jira      = "DI-4174"
    ManagedBy = "terraform"
    Repo      = "eastgenomics/publish-html"
  }
}

provider "aws" {
  region              = var.aws_region
  allowed_account_ids = [var.aws_account_id]
  default_tags { tags = local.tags }
}

# CloudFront certificates and CLOUDFRONT-scope WAF resources must live in us-east-1.
provider "aws" {
  alias               = "us_east_1"
  region              = "us-east-1"
  allowed_account_ids = [var.aws_account_id]
  default_tags { tags = local.tags }
}
