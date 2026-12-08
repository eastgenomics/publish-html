# Separate root and state; applied by the Identity Center administrator.
data "aws_ssoadmin_instances" "this" {}

locals {
  instance_arn = tolist(data.aws_ssoadmin_instances.this.arns)[0]
}

resource "aws_ssoadmin_permission_set" "publish" {
  name             = var.permission_set_name # "claude-code-publish"
  description      = "Publish HTML pages from Claude Code to s3://${var.bucket_name}/${var.prefix}/ (create-only)"
  instance_arn     = local.instance_arn
  session_duration = "PT1H"
}

data "aws_iam_policy_document" "publish" {
  statement {
    sid       = "PutClaudeCodePagesCreateOnly"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["arn:aws:s3:::${var.bucket_name}/${var.prefix}/*"]
    condition {
      test     = "StringEquals"
      variable = "s3:if-none-match"
      values   = ["*"]
    }
  }
}

resource "aws_ssoadmin_permission_set_inline_policy" "publish" {
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.publish.arn
  inline_policy      = data.aws_iam_policy_document.publish.json
}

resource "aws_ssoadmin_account_assignment" "publishers" {
  for_each           = { for a in var.assignments : "${a.principal_type}:${a.principal_id}" => a }
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.publish.arn
  principal_type     = each.value.principal_type # "USER" for the pilot, "GROUP" at rollout
  principal_id       = each.value.principal_id
  target_type        = "AWS_ACCOUNT"
  target_id          = var.target_account_id # "380277572095"
}
