data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
  suffix     = "${local.account_id}-${var.region}"
  data_zones = toset(["bronze", "silver", "gold", "quarantine"])
}

# One customer-managed key for all data zones + the Protegrity secret.
resource "aws_kms_key" "data" {
  description             = "secure-lakehouse data key (S3 zones + Protegrity secret)"
  enable_key_rotation     = true
  deletion_window_in_days = 7

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "EnableIAMPoliciesInThisAccount"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${local.account_id}:root" }
      Action    = "kms:*"
      Resource  = "*"
    }]
  })
}

resource "aws_kms_alias" "data" {
  name          = "alias/lakehouse-data"
  target_key_id = aws_kms_key.data.key_id
}

# bronze = raw tokens, silver = cleaned, gold = aggregates, quarantine = failed protection
module "zone" {
  source        = "../../modules/secure-bucket"
  for_each      = local.data_zones
  name          = "lakehouse-${each.key}-${local.suffix}"
  kms_key_arn   = aws_kms_key.data.arn
  force_destroy = true # project teardown; prod: false
}
