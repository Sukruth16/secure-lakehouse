# Step 7B — APPLY identity for GitHub Actions. Assumable ONLY by jobs running in the GitHub
# environment "production" (required reviewer + main only). Guardrails: it can build the lakehouse,
# but it can never read data, change its own (or the plan role's) permissions, create long-lived
# credentials, stop the audit trail, or destroy the encryption key.

locals {
  ci_role_arns = [
    "arn:aws:iam::${local.account_id}:role/lakehouse-ci-plan",
    "arn:aws:iam::${local.account_id}:role/lakehouse-ci-apply",
  ]
}

resource "aws_iam_role" "ci_apply" {
  name                 = "lakehouse-ci-apply"
  description          = "GitHub Actions apply, production environment only (human approval). No data, no self-edit"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "GitHubOidcProductionEnvironmentOnly"
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "${local.github_sub_prefix}:environment:production"
        }
      }
    }]
  })
}

# Everything except IAM/Organizations/Account (AWS-managed). IAM is granted separately and narrowly below.
resource "aws_iam_role_policy_attachment" "ci_apply_poweruser" {
  role       = aws_iam_role.ci_apply.name
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess"
}

resource "aws_iam_role_policy" "ci_apply" {
  name = "ci-apply-scoped-iam-and-guardrails"
  role = aws_iam_role.ci_apply.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadIam"
        Effect   = "Allow"
        Action   = ["iam:Get*", "iam:List*"]
        Resource = "*"
      },
      {
        Sid    = "ManageOnlyLakehouseRoles"
        Effect = "Allow"
        Action = ["iam:CreateRole", "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateRoleDescription",
          "iam:UpdateAssumeRolePolicy", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:AttachRolePolicy",
        "iam:DetachRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:PassRole"]
        Resource = "arn:aws:iam::${local.account_id}:role/lakehouse-*"
      },
      {
        # Read stays allowed (Terraform must refresh them); every WRITE is denied. Changing the
        # pipeline's own identities is a break-glass, admin-only change from a laptop.
        Sid    = "NeverEditThePipelineIdentities"
        Effect = "Deny"
        Action = ["iam:UpdateAssumeRolePolicy", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:AttachRolePolicy",
          "iam:DetachRolePolicy", "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateRoleDescription",
          "iam:PutRolePermissionsBoundary", "iam:DeleteRolePermissionsBoundary", "iam:TagRole", "iam:UntagRole",
          "iam:PassRole", "iam:DeleteOpenIDConnectProvider", "iam:UpdateOpenIDConnectProviderThumbprint",
          "iam:AddClientIDToOpenIDConnectProvider", "iam:RemoveClientIDFromOpenIDConnectProvider",
        "iam:TagOpenIDConnectProvider", "iam:UntagOpenIDConnectProvider"]
        Resource = concat(local.ci_role_arns, [aws_iam_openid_connect_provider.github.arn])
      },
      {
        Sid      = "NeverCreateLongLivedCredentials"
        Effect   = "Deny"
        Action   = ["iam:CreateUser", "iam:CreateAccessKey", "iam:CreateLoginProfile", "iam:UpdateLoginProfile"]
        Resource = "*"
      },
      {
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
      },
      {
        Sid      = "NeverBlindTheAuditOrDestroyTheKey"
        Effect   = "Deny"
        Action   = ["cloudtrail:StopLogging", "cloudtrail:DeleteTrail", "kms:ScheduleKeyDeletion", "kms:DisableKey"]
        Resource = "*"
      }
    ]
  })
}

output "ci_apply_role_arn" {
  value = aws_iam_role.ci_apply.arn
}
