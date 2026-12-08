# Shared by both sites: zone, WAF, response headers, access-log bucket, DNAnexus OIDC provider.
# Copied from eggd_publish_html main.tf; the only change is the logs bucket policy, which now
# lets both site buckets write S3 server access logs.

locals {
  fqdn      = "${var.subdomain}.${var.parent_domain}"
  oidc_host = "job-oidc.dnanexus.com"
  oidc_arn  = var.create_oidc_provider ? aws_iam_openid_connect_provider.dnanexus[0].arn : data.aws_iam_openid_connect_provider.dnanexus[0].arn
}

data "aws_cloudfront_cache_policy" "caching_optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_canonical_user_id" "current" {}

data "aws_cloudfront_log_delivery_canonical_user_id" "current" {}

resource "aws_iam_openid_connect_provider" "dnanexus" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://${local.oidc_host}"
  client_id_list = [var.audience]
  # thumbprint_list omitted: IAM validates the IdP certificate against its trusted root CAs.
}

data "aws_iam_openid_connect_provider" "dnanexus" {
  count = var.create_oidc_provider ? 0 : 1
  url   = "https://${local.oidc_host}"
}

resource "aws_s3_bucket" "logs" {
  #checkov:skip=CKV_AWS_18:This is the log bucket
  #checkov:skip=CKV_AWS_21:Logs expire by lifecycle; versioning would keep them
  #checkov:skip=CKV_AWS_144:No replication needed for access logs
  #checkov:skip=CKV_AWS_145:CloudFront standard logging does not support SSE-KMS targets
  #checkov:skip=CKV2_AWS_62:No consumer for event notifications
  bucket = var.log_bucket_name
}

resource "aws_s3_bucket_ownership_controls" "logs" {
  #checkov:skip=CKV2_AWS_65:CloudFront standard logging writes via an ACL grant, so ACLs must be enabled
  bucket = aws_s3_bucket.logs.id
  rule { object_ownership = "BucketOwnerPreferred" }
}

resource "aws_s3_bucket_acl" "logs" {
  bucket = aws_s3_bucket.logs.id
  access_control_policy {
    owner { id = data.aws_canonical_user_id.current.id }
    grant {
      grantee {
        id   = data.aws_canonical_user_id.current.id
        type = "CanonicalUser"
      }
      permission = "FULL_CONTROL"
    }
    grant {
      grantee {
        id   = data.aws_cloudfront_log_delivery_canonical_user_id.current.id
        type = "CanonicalUser"
      }
      permission = "FULL_CONTROL"
    }
  }
  depends_on = [aws_s3_bucket_ownership_controls.logs]
}

resource "aws_s3_bucket_public_access_block" "logs" {
  bucket                  = aws_s3_bucket.logs.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id
  rule {
    id     = "expire-logs"
    status = "Enabled"
    filter {}
    expiration { days = var.log_retention_days }
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
}

data "aws_iam_policy_document" "logs_bucket" {
  statement {
    sid       = "S3ServerAccessLogs"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.logs.arn}/s3/*"]
    principals {
      type        = "Service"
      identifiers = ["logging.s3.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = [module.dnanexus.bucket_arn, module.claude_code.bucket_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }
  }
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.logs.arn, "${aws_s3_bucket.logs.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "logs" {
  bucket     = aws_s3_bucket.logs.id
  policy     = data.aws_iam_policy_document.logs_bucket.json
  depends_on = [aws_s3_bucket_public_access_block.logs]
}

resource "aws_wafv2_ip_set" "hospital" {
  provider           = aws.us_east_1
  name               = "${var.name}-hospital-egress"
  description        = "Hospital egress CIDRs allowed to open ${local.fqdn}"
  scope              = "CLOUDFRONT"
  ip_address_version = "IPV4"
  addresses          = var.allowed_cidrs
}

resource "aws_wafv2_web_acl" "site" {
  #checkov:skip=CKV_AWS_192:Static S3 content, no Java; everything outside the IP set is blocked
  #checkov:skip=CKV2_AWS_31:CloudFront access logs already record client IP and status of blocked requests
  provider    = aws.us_east_1
  name        = "${var.name}-site"
  description = "Default block, allow only the hospital egress IP set"
  scope       = "CLOUDFRONT"

  default_action {
    block {}
  }

  rule {
    name     = "allow-hospital-egress"
    priority = 0
    action {
      allow {}
    }
    statement {
      ip_set_reference_statement { arn = aws_wafv2_ip_set.hospital.arn }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-allow-hospital"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.name}-site"
    sampled_requests_enabled   = true
  }
}

resource "aws_route53_zone" "site" {
  #checkov:skip=CKV2_AWS_38:No DNSSEC on the parent domain (as for blue-rag)
  #checkov:skip=CKV2_AWS_39:DNS query logging not needed; access is logged at CloudFront
  name    = local.fqdn
  comment = "Delegated zone for ${local.fqdn}; its NS records must be added to ${var.parent_domain} in the main AWS account"
}

resource "aws_cloudfront_response_headers_policy" "site" {
  #checkov:skip=CKV_AWS_259:HSTS is set (2 years, includeSubDomains); preload is not appropriate for one subdomain
  name    = "${var.name}-headers"
  comment = "Security headers; no Referer to the CDNs the viewer loads from; keep out of search engines"

  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 63072000
      include_subdomains         = true
      override                   = true
    }
    content_type_options { override = true }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
  }

  custom_headers_config {
    items {
      header   = "X-Robots-Tag"
      value    = "noindex, nofollow, noarchive"
      override = true
    }
  }
}
