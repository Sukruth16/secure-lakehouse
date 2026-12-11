locals {
  trust_this_account = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${local.account_id}:root" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Persona: pipeline service — write tokens to bronze/quarantine, read Protegrity secret. Cannot read data.
resource "aws_iam_role" "pipeline" {
  name                 = "lakehouse-pipeline"
  description          = "Protection consumer: protect-only, write bronze/quarantine"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "pipeline" {
  name = "pipeline-least-privilege"
  role = aws_iam_role.pipeline.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteBronzeAndQuarantine"
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = ["${module.zone["bronze"].arn}/*", "${module.zone["quarantine"].arn}/*"]
      },
      {
        Sid      = "ListBronzeAndQuarantine"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [module.zone["bronze"].arn, module.zone["quarantine"].arn]
      },
      {
        Sid       = "EncryptOnlyViaS3"
        Effect    = "Allow"
        Action    = ["kms:GenerateDataKey"]
        Resource  = aws_kms_key.data.arn
        Condition = { StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" } }
      },
      {
        Sid      = "ReadProtegritySecret"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.protegrity.arn
      },
      {
        Sid       = "DecryptOnlyViaSecretsManager"
        Effect    = "Allow"
        Action    = ["kms:Decrypt"]
        Resource  = aws_kms_key.data.arn
        Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com" } }
      }
    ]
  })
}

# Persona (sample reader): data analyst — read gold only. Rest of the matrix in Step 5.
resource "aws_iam_role" "analyst" {
  name                 = "lakehouse-data-analyst"
  description          = "Sample reader persona: gold zone read-only"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "analyst" {
  name = "analyst-gold-read-only"
  role = aws_iam_role.analyst.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadGoldOnly"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${module.zone["gold"].arn}/*"
      },
      {
        Sid      = "ListGold"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = module.zone["gold"].arn
      },
      {
        Sid       = "DecryptOnlyViaS3"
        Effect    = "Allow"
        Action    = ["kms:Decrypt"]
        Resource  = aws_kms_key.data.arn
        Condition = { StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" } }
      }
    ]
  })
}

# Persona: data engineer — read bronze, read/write silver + gold. No quarantine, no secret, no bronze writes.
resource "aws_iam_role" "data_engineer" {
  name                 = "lakehouse-data-engineer"
  description          = "Spark jobs: bronze read, silver/gold read-write"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "data_engineer" {
  name = "data-engineer-medallion"
  role = aws_iam_role.data_engineer.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadBronze"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${module.zone["bronze"].arn}/*"
      },
      {
        Sid      = "ReadWriteSilverGold"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = ["${module.zone["silver"].arn}/*", "${module.zone["gold"].arn}/*"]
      },
      {
        Sid      = "ListMedallionZones"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [module.zone["bronze"].arn, module.zone["silver"].arn, module.zone["gold"].arn]
      },
      {
        Sid       = "KmsOnlyViaS3"
        Effect    = "Allow"
        Action    = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource  = aws_kms_key.data.arn
        Condition = { StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" } }
      }
    ]
  })
}
