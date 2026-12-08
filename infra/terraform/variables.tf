variable "aws_account_id" {
  description = "Account to deploy into. The provider refuses to run against any other account."
  type        = string
  default     = "380277572095"
}

variable "aws_region" {
  description = "Region of the S3 bucket (and the regional STS endpoint the app calls)."
  type        = string
  default     = "eu-west-2"
}

variable "name" {
  description = "Name prefix for CloudFront, WAF and IAM resources."
  type        = string
  default     = "eggd-publish-html"
}

variable "parent_domain" {
  description = "Parent domain, registered and managed in the main AWS account. Terraform creates a delegated hosted zone for <subdomain>.<parent_domain> in this account; its NS records must then be added to the parent zone by hand (one-time step, as for blue-rag)."
  type        = string
  default     = "genomics-resources.uk"
}

variable "subdomain" {
  description = "Subdomain label; the site is served at https://<subdomain>.<parent_domain>/<prefix>/."
  type        = string
  default     = "east"
}

variable "bucket_name" {
  description = "S3 bucket holding the published HTML files. No dots (breaks TLS on virtual-hosted S3 hostnames)."
  type        = string
  default     = "cancer-igv"
}

variable "prefix" {
  description = "Key prefix (and URL path) for published files. No leading or trailing slash."
  type        = string
  default     = "igv"
}

variable "retention_days" {
  description = "Published files are deleted this many days after upload (S3 rounds to the next midnight UTC)."
  type        = number
  default     = 100
}

variable "allowed_cidrs" {
  description = "IPv4 CIDRs allowed to open the site (hospital egress), each /24 or narrower. Same values as blue-rag's allowed_web_cidrs. Set in terraform.tfvars (gitignored)."
  type        = list(string)
  validation {
    # IPv4 dotted-quad with an explicit prefix of /24../32: a typo such as /2 or an IPv6 range
    # must fail the plan instead of opening the viewers to a large part of the internet.
    condition = length(var.allowed_cidrs) > 0 && alltrue([
      for c in var.allowed_cidrs :
      can(regex("^(\\d{1,3}\\.){3}\\d{1,3}/(2[4-9]|3[0-2])$", c)) && can(cidrhost(c, 0))
    ])
    error_message = "allowed_cidrs must be a non-empty list of IPv4 CIDRs with a prefix of /24 to /32."
  }
}

variable "create_oidc_provider" {
  description = "Create the IAM OIDC provider for https://job-oidc.dnanexus.com. Set false if the account already has one; then add var.audience to its audiences (client IDs) by hand."
  type        = bool
  default     = true
}

variable "audience" {
  description = "aud claim the app requests in its DNAnexus job identity token. Must match targets/dnanexus.json."
  type        = string
  default     = "eggd-publish-html"
}

variable "dnanexus_apps" {
  description = "DNAnexus apps allowed to publish to the DNAnexus site (bare names, no 'app-' prefix). Each can write to the same prefix."
  type        = list(string)
  default     = ["eggd_publish_html"]
  validation {
    condition     = length(var.dnanexus_apps) > 0 && alltrue([for a in var.dnanexus_apps : can(regex("^[a-z0-9_.-]+$", a))])
    error_message = "dnanexus_apps must be a non-empty list of bare app names."
  }
}

variable "role_name" {
  description = "IAM role assumed by the app. Its ARN must match targets/dnanexus.json."
  type        = string
  default     = "eggd-publish-html"
}

variable "log_bucket_name" {
  description = "S3 bucket for CloudFront access logs (client IP, time, URL, status)."
  type        = string
  default     = "cancer-igv-logs"
}

variable "log_retention_days" {
  description = "CloudFront access logs are deleted after this many days."
  type        = number
  default     = 365
}

variable "claude_code_subdomain" {
  description = "Label of the Claude Code site; it is served at https://<label>.<subdomain>.<parent_domain>/<claude_code_prefix>/."
  type        = string
  default     = "pages"
}

variable "claude_code_bucket_name" {
  description = "S3 bucket holding pages published from Claude Code. No dots."
  type        = string
  default     = "binfx-claude-pages"
}

variable "claude_code_prefix" {
  description = "Key prefix (and URL path) for pages published from Claude Code. No leading or trailing slash."
  type        = string
  default     = "claude"
}

variable "claude_code_retention_days" {
  description = "Pages published from Claude Code are deleted this many days after upload."
  type        = number
  default     = 365
}
