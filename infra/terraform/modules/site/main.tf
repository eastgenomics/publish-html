terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.us_east_1]
    }
  }
}

locals {
  object_arn = "${aws_s3_bucket.site.arn}/${var.prefix}/*"
}

resource "aws_s3_bucket" "site" {
  #checkov:skip=CKV_AWS_21:No versioning by design: expired files must really be deleted
  #checkov:skip=CKV_AWS_144:No replication: files are copies of DNAnexus outputs, kept 100 days
  #checkov:skip=CKV_AWS_145:SSE-S3 is enough here; SSE-KMS would need KMS grants for CloudFront OAC
  #checkov:skip=CKV2_AWS_62:No consumer for event notifications
  bucket = var.bucket_name
}

# Server access logs record PutObject requests with the role session name (the DNAnexus job ID).
# Delivery is best-effort (AWS does not guarantee every record); CloudTrail S3 data events would
# be needed for a complete audit trail.
resource "aws_s3_bucket_logging" "site" {
  bucket        = aws_s3_bucket.site.id
  target_bucket = var.log_bucket_id
  target_prefix = "s3/${var.bucket_name}/"
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

# No versioning: an expired object is then really deleted, not kept as a noncurrent version.
resource "aws_s3_bucket_lifecycle_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    id     = "expire-published-html"
    status = "Enabled"
    filter { prefix = "${var.prefix}/" }
    expiration { days = var.retention_days }
  }
  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
}

data "aws_iam_policy_document" "site_bucket" {
  statement {
    sid       = "CloudFrontReadPublished"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = [local.object_arn]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.site.arn]
    }
  }
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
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

resource "aws_s3_bucket_policy" "site" {
  bucket     = aws_s3_bucket.site.id
  policy     = data.aws_iam_policy_document.site_bucket.json
  depends_on = [aws_s3_bucket_public_access_block.site]
}

resource "aws_acm_certificate" "site" {
  provider          = aws.us_east_1
  domain_name       = var.fqdn
  validation_method = "DNS"
  lifecycle { create_before_destroy = true }
}

resource "aws_route53_record" "cert_validation" {
  for_each = {
    for dvo in aws_acm_certificate.site.domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  }
  zone_id         = var.zone_id
  name            = each.value.name
  type            = each.value.type
  records         = [each.value.record]
  ttl             = 300
  allow_overwrite = true
}

# Waits until the NS delegation in the parent zone is in place.
resource "aws_acm_certificate_validation" "site" {
  provider                = aws.us_east_1
  certificate_arn         = aws_acm_certificate.site.arn
  validation_record_fqdns = [for r in aws_route53_record.cert_validation : r.fqdn]
}

resource "aws_route53_record" "site" {
  zone_id = var.zone_id
  name    = var.fqdn
  type    = "A"
  alias {
    name                   = aws_cloudfront_distribution.site.domain_name
    zone_id                = aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "${var.name}-oac"
  description                       = "CloudFront -> s3://${var.bucket_name}"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_distribution" "site" {
  #checkov:skip=CKV_AWS_305:No root page by design; / returns 403
  #checkov:skip=CKV_AWS_310:Single S3 origin; no failover origin
  #checkov:skip=CKV2_AWS_47:Static S3 content, no Java; everything outside the IP set is blocked
  #checkov:skip=CKV_AWS_374:The WAF IP allow-list is stricter than a geo restriction
  enabled         = true
  comment         = "${var.name}: ${var.fqdn}/${var.prefix}/ (hospital network only)"
  aliases         = [var.fqdn]
  price_class     = "PriceClass_100"
  http_version    = "http2and3"
  is_ipv6_enabled = false # the WAF allow-list is IPv4 only; IPv4-only keeps clients on it
  web_acl_id      = var.web_acl_arn

  origin {
    origin_id                = "s3-${var.bucket_name}"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  default_cache_behavior {
    target_origin_id           = "s3-${var.bucket_name}"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = var.cache_policy_id
    response_headers_policy_id = var.headers_policy_id
  }

  logging_config {
    bucket          = var.log_bucket_domain_name
    prefix          = var.cloudfront_log_prefix
    include_cookies = false
  }

  restrictions {
    geo_restriction { restriction_type = "none" } # the WAF IP allow-list is stricter than any geo rule
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.site.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

}
