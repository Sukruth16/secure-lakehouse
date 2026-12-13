# Step 6 — CI/CD identity: GitHub Actions logs in to AWS with OIDC (no stored keys).
# This file creates ONLY the read-only PLAN identity. The apply identity (behind a human approval)
# comes in Step 7, once the repo is public and GitHub environments with required reviewers are available.

variable "tf_state_bucket" {
  description = "Terraform state bucket name (from backend.hcl). Set TF_VAR_tf_state_bucket; never hard-code."
  type        = string
}

locals {
  # Repo created after 2026-07-15 => GitHub's immutable subject format (owner@ID/repo@ID).
  # Read from: gh api repos/<owner>/<repo>/actions/oidc/customization/sub
  github_sub_prefix = "repo:Sukruth16@182726316/secure-lakehouse@1489355358"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "ci_plan" {
  name                 = "lakehouse-ci-plan"
  description          = "GitHub Actions: terraform plan only. Read-only, explicit deny on data, secrets, logs, detokenize"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "GitHubOidcThisRepoOnly"
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          # pull requests and pushes to main of THIS repo (by immutable ID) — nothing else
          "token.actions.githubusercontent.com:sub" = [
            "${local.github_sub_prefix}:pull_request",
            "${local.github_sub_prefix}:ref:refs/heads/main",
          ]
        }
      }
    }]
  })
}

# Terraform must READ every resource's configuration to compute a plan.
resource "aws_iam_role_policy_attachment" "ci_plan_readonly" {
  role       = aws_iam_role.ci_plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy" "ci_plan" {
  name = "ci-plan-state-read-and-data-deny"
  role = aws_iam_role.ci_plan.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadTerraformState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:ListBucket"]
        Resource = ["arn:aws:s3:::${var.tf_state_bucket}", "arn:aws:s3:::${var.tf_state_bucket}/*"]
      },
      {
        Sid      = "DecryptStateOnlyViaS3"
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = "*"
        Condition = {
          StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" }
          StringLike = { "kms:EncryptionContext:aws:s3:arn" = [
            "arn:aws:s3:::${var.tf_state_bucket}", "arn:aws:s3:::${var.tf_state_bucket}/*"
          ] }
        }
      },
      {
        # ReadOnlyAccess includes s3:GetObject everywhere: the pipeline must never read lake data,
        # query results or audit logs. Explicit Deny beats that Allow.
        Sid    = "NeverReadData"
        Effect = "Deny"
        Action = "s3:GetObject"
        Resource = concat(
          [for z in ["bronze", "silver", "gold", "quarantine"] : "${module.zone[z].arn}/*"],
          ["${module.athena_results.arn}/*", "${module.trail_logs.arn}/*"]
        )
      },
      {
        Sid    = "NeverSecretsQueriesLogsOrDetokenize"
        Effect = "Deny"
        Action = ["secretsmanager:GetSecretValue", "lambda:InvokeFunction", "athena:StartQueryExecution",
          "athena:GetQueryResults", "logs:GetLogEvents", "logs:FilterLogEvents", "logs:StartQuery",
        "logs:GetQueryResults"]
        Resource = "*"
      }
    ]
  })
}

output "ci_plan_role_arn" {
  value = aws_iam_role.ci_plan.arn
}
