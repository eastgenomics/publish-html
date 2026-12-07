data "aws_iam_policy_document" "dnanexus_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = [var.audience]
    }
    condition {
      test     = "StringLike"
      variable = "${local.oidc_host}:sub"
      values   = [for app in var.dnanexus_apps : "app_name;${app};project_id;project-*"]
    }
  }
}

resource "aws_iam_role" "upload" {
  name                 = var.role_name
  description          = "Assumed by DNAnexus apps (${join(", ", var.dnanexus_apps)}) to upload HTML to s3://${var.bucket_name}/${var.prefix}/"
  assume_role_policy   = data.aws_iam_policy_document.dnanexus_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "dnanexus_upload" {
  statement {
    sid       = "PutPublishedHtmlCreateOnly"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = [module.dnanexus.object_arn]
    condition {
      test     = "StringEquals"
      variable = "s3:if-none-match"
      values   = ["*"]
    }
  }
}

resource "aws_iam_role_policy" "upload" {
  name   = "put-published-html"
  role   = aws_iam_role.upload.id
  policy = data.aws_iam_policy_document.dnanexus_upload.json
}
