output "role_arn" {
  description = "targets/dnanexus.json role_arn"
  value       = aws_iam_role.upload.arn
}

output "app_config" {
  description = "Values that must match targets/dnanexus.json"
  value = {
    role_arn = aws_iam_role.upload.arn
    audience = var.audience
    region   = var.aws_region
    bucket   = module.dnanexus.bucket_name
    prefix   = var.prefix
    domain   = local.fqdn
  }
}

output "url_base" {
  value = "https://${local.fqdn}/${var.prefix}/"
}

output "cloudfront_distribution_id" {
  value = module.dnanexus.distribution_id
}

output "cloudfront_domain_name" {
  value = module.dnanexus.cloudfront_domain_name
}

output "subdomain_ns_servers" {
  description = "Add these as an NS record for the subdomain label in the parent domain hosted zone (main AWS account). One-time manual step."
  value       = aws_route53_zone.site.name_servers
}

output "claude_code_url_base" {
  description = "Base URL of pages published from Claude Code"
  value       = "https://${module.claude_code.fqdn}/${var.claude_code_prefix}/"
}

output "claude_code_bucket" {
  value = module.claude_code.bucket_name
}

output "claude_code_cloudfront_distribution_id" {
  value = module.claude_code.distribution_id
}
