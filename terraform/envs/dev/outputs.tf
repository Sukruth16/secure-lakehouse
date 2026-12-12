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

output "persona_roles" {
  value = merge({ for k, r in aws_iam_role.reader : k => r.arn },
    { "data-analyst" = aws_iam_role.analyst.arn, "platform-admin" = aws_iam_role.platform_admin.arn,
  "security-admin" = aws_iam_role.security_admin.arn })
}

output "athena_workgroups" {
  value = [for w in aws_athena_workgroup.persona : w.name]
}

output "detokenize_function" {
  value = aws_lambda_function.detokenize.function_name
}

output "security_alerts_topic" {
  value = aws_sns_topic.security_alerts.name
}
