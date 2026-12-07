variable "permission_set_name" {
  description = "Permission set name. The role in the SSO profile is AWSReservedSSO_<name>_<16 hex>, so it must match auth.permission_set in targets/claude-code.json."
  type        = string
  default     = "claude-code-publish"
  validation {
    condition     = length(var.permission_set_name) <= 32 && can(regex("^[\\w+=,.@-]+$", var.permission_set_name))
    error_message = "permission_set_name must be at most 32 characters from [A-Za-z0-9_+=,.@-]."
  }
}

variable "bucket_name" {
  description = "Claude Code site bucket (the claude_code module's bucket_name in ../terraform)."
  type        = string
  default     = "binfx-claude-pages"
}

variable "prefix" {
  description = "Claude Code site key prefix (claude_code_prefix in ../terraform)."
  type        = string
  default     = "claude"
}

variable "target_account_id" {
  description = "Account that holds the Claude Code site bucket; the permission set is assigned in this account."
  type        = string
  default     = "380277572095"
  validation {
    condition     = can(regex("^\\d{12}$", var.target_account_id))
    error_message = "target_account_id must be 12 digits."
  }
}

variable "assignments" {
  description = "Who may publish: USER (pilot) or GROUP (rollout) IDs from Identity Center. Set in a gitignored terraform.tfvars (see terraform.tfvars.example)."
  type = list(object({
    principal_type = string
    principal_id   = string
  }))
  validation {
    condition     = alltrue([for a in var.assignments : contains(["USER", "GROUP"], a.principal_type)])
    error_message = "principal_type must be USER or GROUP."
  }
}

variable "aws_region" {
  description = "Region of the Identity Center instance."
  type        = string
  default     = "eu-west-2"
}
