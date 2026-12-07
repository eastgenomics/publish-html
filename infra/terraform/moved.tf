# Every resource that moved into module.dnanexus keeps its state: no destroy, no replacement.
moved {
  from = aws_s3_bucket.site
  to   = module.dnanexus.aws_s3_bucket.site
}
moved {
  from = aws_s3_bucket_logging.site
  to   = module.dnanexus.aws_s3_bucket_logging.site
}
moved {
  from = aws_s3_bucket_ownership_controls.site
  to   = module.dnanexus.aws_s3_bucket_ownership_controls.site
}
moved {
  from = aws_s3_bucket_public_access_block.site
  to   = module.dnanexus.aws_s3_bucket_public_access_block.site
}
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.site
  to   = module.dnanexus.aws_s3_bucket_server_side_encryption_configuration.site
}
moved {
  from = aws_s3_bucket_lifecycle_configuration.site
  to   = module.dnanexus.aws_s3_bucket_lifecycle_configuration.site
}
moved {
  from = aws_s3_bucket_policy.site
  to   = module.dnanexus.aws_s3_bucket_policy.site
}
moved {
  from = aws_acm_certificate.site
  to   = module.dnanexus.aws_acm_certificate.site
}
moved {
  from = aws_route53_record.cert_validation
  to   = module.dnanexus.aws_route53_record.cert_validation
}
moved {
  from = aws_acm_certificate_validation.site
  to   = module.dnanexus.aws_acm_certificate_validation.site
}
moved {
  from = aws_route53_record.site
  to   = module.dnanexus.aws_route53_record.site
}
moved {
  from = aws_cloudfront_origin_access_control.site
  to   = module.dnanexus.aws_cloudfront_origin_access_control.site
}
moved {
  from = aws_cloudfront_distribution.site
  to   = module.dnanexus.aws_cloudfront_distribution.site
}
