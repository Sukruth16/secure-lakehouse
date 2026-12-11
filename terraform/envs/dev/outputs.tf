output "data_buckets" {
  value = { for zone, m in module.zone : zone => m.id }
}

output "kms_alias" {
  value = aws_kms_alias.data.name
}

output "cloudtrail_bucket" {
  value = module.trail_logs.id
}

output "protegrity_secret_name" {
  value = aws_secretsmanager_secret.protegrity.name
}

output "roles" {
  value = {
    pipeline = aws_iam_role.pipeline.arn
    analyst  = aws_iam_role.analyst.arn
  }
}

output "data_engineer_role" {
  value = aws_iam_role.data_engineer.arn
}
