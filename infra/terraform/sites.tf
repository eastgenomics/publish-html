module "dnanexus" {
  source    = "./modules/site"
  providers = { aws = aws, aws.us_east_1 = aws.us_east_1 }

  name                   = var.name   # "eggd-publish-html": existing names unchanged
  fqdn                   = local.fqdn # east.genomics-resources.uk
  zone_id                = aws_route53_zone.site.zone_id
  bucket_name            = var.bucket_name    # cancer-igv
  prefix                 = var.prefix         # igv
  retention_days         = var.retention_days # 100
  web_acl_arn            = aws_wafv2_web_acl.site.arn
  headers_policy_id      = aws_cloudfront_response_headers_policy.site.id
  cache_policy_id        = data.aws_cloudfront_cache_policy.caching_optimized.id
  log_bucket_id          = aws_s3_bucket.logs.id
  log_bucket_domain_name = aws_s3_bucket.logs.bucket_domain_name
  cloudfront_log_prefix  = "cloudfront/"

  depends_on = [aws_s3_bucket_acl.logs] # CloudFront logging needs the ACL grant first
}

module "claude_code" {
  source    = "./modules/site"
  providers = { aws = aws, aws.us_east_1 = aws.us_east_1 }

  name                   = "claude-code-pages"
  fqdn                   = "${var.claude_code_subdomain}.${local.fqdn}"
  zone_id                = aws_route53_zone.site.zone_id
  bucket_name            = var.claude_code_bucket_name
  prefix                 = var.claude_code_prefix
  retention_days         = var.claude_code_retention_days
  web_acl_arn            = aws_wafv2_web_acl.site.arn
  headers_policy_id      = aws_cloudfront_response_headers_policy.site.id
  cache_policy_id        = data.aws_cloudfront_cache_policy.caching_optimized.id
  log_bucket_id          = aws_s3_bucket.logs.id
  log_bucket_domain_name = aws_s3_bucket.logs.bucket_domain_name
  cloudfront_log_prefix  = "cloudfront-claude-code/"

  depends_on = [aws_s3_bucket_acl.logs]
}
