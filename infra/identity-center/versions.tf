terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.81, < 7.0"
    }
  }

  # Own state, separate from ../terraform. The bucket belongs to whichever account the Identity
  # Center administrator works in, so it is supplied at init time:
  #   terraform init -backend-config="bucket=<state bucket>" -backend-config="region=<region>"
  backend "s3" {
    key          = "publish-html/identity-center.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project   = "publish-html"
      ManagedBy = "terraform"
      Repo      = "eastgenomics/publish-html"
    }
  }
}
