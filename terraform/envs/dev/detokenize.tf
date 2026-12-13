# Step 5B — audited detokenize service: the ONLY path from tokens back to clear values.
# Who may call: fraud-investigator only (IAM). What a call may do: enforced in lambda/detokenize/handler.py.
# Who DID call: CloudTrail data events (audit.tf). Unusual use: CloudWatch alarms -> email.

variable "alert_email" {
  description = "Email for security alerts (set TF_VAR_alert_email in .envrc; never commit it). Empty = no subscription."
  type        = string
  default     = ""
  sensitive   = true # an email address is personal data: keep it out of plan logs
}

locals {
  detok_name = "lakehouse-detokenize"
}

data "archive_file" "detokenize" {
  type        = "zip"
  source_dir  = "${path.module}/../../../build/detokenize" # produced by lambda/build.sh
  output_path = "${path.module}/../../../build/detokenize.zip"
}

# ---------------------------------------------------------------- function identity (least privilege)
resource "aws_iam_role" "detokenize_fn" {
  name        = "${local.detok_name}-fn"
  description = "Execution role for the detokenize Lambda: read Protegrity secret + write own logs, nothing else"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_cloudwatch_log_group" "detokenize" {
  name              = "/aws/lambda/${local.detok_name}"
  retention_in_days = 365
}

resource "aws_iam_role_policy" "detokenize_fn" {
  name = "detokenize-fn-least-privilege"
  role = aws_iam_role.detokenize_fn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadProtegrityCredentials"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = aws_secretsmanager_secret.protegrity.arn
      },
      {
        Sid       = "DecryptSecretOnlyViaSecretsManager"
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = aws_kms_key.data.arn
        Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com" } }
      },
      {
        Sid      = "WriteOwnLogsOnly"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.detokenize.arn}:*"
      }
    ]
  })
}

resource "aws_lambda_function" "detokenize" {
  function_name    = local.detok_name
  description      = "Detokenize up to 10 tokens for an approved fraud case (audited)"
  role             = aws_iam_role.detokenize_fn.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.detokenize.output_path
  source_code_hash = data.archive_file.detokenize.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      SECRET_ID = aws_secretsmanager_secret.protegrity.name # the NAME of the secret, not its value
      PTY_STATS = "false"
    }
  }

  depends_on = [aws_cloudwatch_log_group.detokenize, aws_iam_role_policy.detokenize_fn]
}

# ---------------------------------------------------------------- who may call it
resource "aws_iam_role_policy" "investigator_detokenize" {
  name = "fraud-investigator-detokenize"
  role = aws_iam_role.reader["fraud-investigator"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "InvokeDetokenizeOnly"
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.detokenize.arn
    }]
  })
}

# ---------------------------------------------------------------- detection
resource "aws_sns_topic" "security_alerts" {
  name = "lakehouse-security-alerts"
  # Accepted risk (docs/threat-model.md): not CMK-encrypted. CloudWatch alarms cannot publish to a topic
  # using the AWS-managed SNS key, and alarm messages carry metric names/counts only — never data.
}

resource "aws_sns_topic_subscription" "security_email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.security_alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email # you must click "Confirm subscription" in the email AWS sends
}

resource "aws_cloudwatch_metric_alarm" "detokenize_spike" {
  alarm_name          = "${local.detok_name}-invocation-spike"
  alarm_description   = "More than 10 detokenize calls in 5 minutes: possible bulk extraction"
  namespace           = "AWS/Lambda"
  metric_name         = "Invocations"
  dimensions          = { FunctionName = aws_lambda_function.detokenize.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 10
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.security_alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "detokenize_rejected" {
  alarm_name          = "${local.detok_name}-rejected-requests"
  alarm_description   = "3+ rejected detokenize requests in 5 minutes: possible probing or misuse"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.detokenize.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 3
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.security_alerts.arn]
}
