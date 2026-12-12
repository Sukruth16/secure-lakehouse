# Step 5 — role-based access: Glue catalog + Athena workgroups + per-persona roles.
# Onboarding-as-data: to add a persona, add one line to local.readers. Everything else is generated.

locals {
  glue_db = "lakehouse_gold"

  # gold table -> columns (name, type). Must match the Parquet written by spark/silver_to_gold.py.
  gold_tables = {
    dim_customer = [
      ["event_id", "string"], ["event_ts", "timestamp"], ["customer_id", "string"], ["ssn_token", "string"],
      ["first_name_token", "string"], ["last_name_token", "string"], ["email_token", "string"],
      ["phone_token", "string"], ["street_token", "string"], ["zip_token", "string"], ["dob_token", "string"],
      ["city", "string"], ["state", "string"], ["ssn_last4", "string"], ["phone_last4", "string"],
      ["zip3", "string"], ["email_domain", "string"], ["birth_year", "bigint"], ["age_band", "string"],
      ["version", "int"], ["valid_from", "timestamp"], ["valid_to", "timestamp"], ["is_current", "boolean"],
      ["customer_sk", "string"],
    ]
    dim_account = [
      ["account_token", "string"], ["customer_id", "string"], ["account_type", "string"], ["card_token", "string"],
      ["opened_date", "date"], ["account_last4", "string"], ["card_last4", "string"],
    ]
    fact_transactions = [
      ["txn_id", "string"], ["event_ts", "timestamp"], ["dt", "date"], ["account_token", "string"],
      ["customer_id", "string"], ["amount_cents", "bigint"], ["currency", "string"], ["mcc", "string"],
      ["channel", "string"], ["account_known", "boolean"],
    ]
    agg_daily_spend = [
      ["dt", "date"], ["channel", "string"], ["mcc", "string"], ["txn_count", "bigint"],
      ["total_amount_cents", "bigint"], ["avg_amount_cents", "bigint"],
    ]
    serving_analyst_customer = [
      ["customer_id", "string"], ["ssn_token", "string"], ["email_domain", "string"], ["phone_last4", "string"],
      ["birth_year", "bigint"], ["city", "string"], ["state", "string"], ["zip3", "string"],
    ]
    serving_ds_customer = [
      ["customer_id", "string"], ["ssn_token", "string"], ["age_band", "string"], ["zip3", "string"],
      ["state", "string"],
    ]
    serving_support_customer = [
      ["customer_id", "string"], ["ssn_last4", "string"], ["phone_last4", "string"], ["city", "string"],
      ["state", "string"],
    ]
    serving_support_account = [
      ["customer_id", "string"], ["account_type", "string"], ["account_last4", "string"], ["card_last4", "string"],
    ]
  }

  # persona -> gold tables it may query (docs/access-matrix.md)
  readers = {
    "data-analyst"       = ["serving_analyst_customer", "fact_transactions", "agg_daily_spend"]
    "business-analyst"   = ["agg_daily_spend"]
    "data-scientist"     = ["serving_ds_customer", "fact_transactions", "agg_daily_spend"]
    "customer-support"   = ["serving_support_customer", "serving_support_account"]
    "fraud-investigator" = ["dim_customer", "dim_account", "fact_transactions", "agg_daily_spend"]
  }
  # data-analyst already exists (aws_iam_role.analyst); the others are created here
  new_readers = { for k, v in local.readers : k => v if k != "data-analyst" }
}

# ---------------------------------------------------------------- catalog
resource "aws_glue_catalog_database" "gold" {
  name        = local.glue_db
  description = "secure-lakehouse gold + per-persona serving tables (tokens/masked only)"
}

resource "aws_glue_catalog_table" "gold" {
  for_each      = local.gold_tables
  name          = each.key
  database_name = aws_glue_catalog_database.gold.name
  table_type    = "EXTERNAL_TABLE"
  parameters = {
    classification = "parquet"
    EXTERNAL       = "TRUE"
  }

  storage_descriptor {
    location      = "s3://${module.zone["gold"].id}/tables/${each.key}/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = each.value
      content {
        name = columns.value[0]
        type = columns.value[1]
      }
    }
  }
}

# ---------------------------------------------------------------- Athena
# Query RESULTS contain data too: own encrypted bucket, one prefix per persona.
module "athena_results" {
  source        = "../../modules/secure-bucket"
  name          = "lakehouse-athena-results-${local.suffix}"
  kms_key_arn   = aws_kms_key.data.arn
  force_destroy = true
}

resource "aws_athena_workgroup" "persona" {
  for_each      = local.readers
  name          = "wg-${each.key}"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true # personas can't send results elsewhere
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = 104857600 # 100 MB per query: cost guardrail

    result_configuration {
      output_location = "s3://${module.athena_results.id}/${each.key}/"
      encryption_configuration {
        encryption_option = "SSE_KMS"
        kms_key_arn       = aws_kms_key.data.arn
      }
    }
  }
}

# ---------------------------------------------------------------- reader personas
data "aws_iam_policy_document" "reader" {
  for_each = local.readers

  statement {
    sid       = "RunQueriesInOwnWorkgroupOnly"
    actions   = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution", "athena:GetWorkGroup"]
    resources = [aws_athena_workgroup.persona[each.key].arn]
  }

  statement {
    sid     = "SeeOnlyAllowedTables"
    actions = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
    resources = concat(
      ["arn:aws:glue:${var.region}:${local.account_id}:catalog",
      "arn:aws:glue:${var.region}:${local.account_id}:database/${local.glue_db}"],
      [for t in each.value : "arn:aws:glue:${var.region}:${local.account_id}:table/${local.glue_db}/${t}"]
    )
  }

  statement {
    sid       = "ReadOnlyAllowedTableFiles"
    actions   = ["s3:GetObject"]
    resources = [for t in each.value : "${module.zone["gold"].arn}/tables/${t}/*"]
  }

  statement {
    sid       = "ListOnlyAllowedTablePrefixes"
    actions   = ["s3:ListBucket"]
    resources = [module.zone["gold"].arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = flatten([for t in each.value : ["tables/${t}/", "tables/${t}/*"]])
    }
  }

  statement {
    sid       = "BucketLocation"
    actions   = ["s3:GetBucketLocation"]
    resources = [module.zone["gold"].arn, module.athena_results.arn]
  }

  statement {
    sid       = "OwnQueryResultsOnly"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${module.athena_results.arn}/${each.key}/*"]
  }

  statement {
    sid       = "ListOwnResultsPrefix"
    actions   = ["s3:ListBucket"]
    resources = [module.athena_results.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${each.key}/", "${each.key}/*"]
    }
  }

  statement {
    sid       = "KmsOnlyViaS3"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.data.arn]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["s3.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "reader" {
  for_each             = local.new_readers
  name                 = "lakehouse-${each.key}"
  description          = "Persona ${each.key}: Athena on ${join(", ", each.value)}"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "reader" {
  for_each = local.new_readers
  name     = "${each.key}-serving-tables"
  role     = aws_iam_role.reader[each.key].id
  policy   = data.aws_iam_policy_document.reader[each.key].json
}

# ---------------------------------------------------------------- separation of duties
# Platform admin: can inspect infrastructure, can NEVER read data, secrets or run queries.
resource "aws_iam_role" "platform_admin" {
  name                 = "lakehouse-platform-admin"
  description          = "Infrastructure visibility only; explicit deny on data"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "platform_admin" {
  name = "platform-admin-no-data"
  role = aws_iam_role.platform_admin.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "InspectInfrastructure"
        Effect = "Allow"
        Action = ["s3:ListAllMyBuckets", "s3:GetBucketLocation", "s3:GetBucketVersioning", "s3:GetEncryptionConfiguration",
          "s3:GetBucketPublicAccessBlock", "s3:GetBucketPolicy", "cloudtrail:DescribeTrails", "cloudtrail:GetTrailStatus",
        "iam:GetRole", "iam:ListRoles", "glue:GetDatabases", "athena:ListWorkGroups"]
        Resource = "*"
      },
      {
        Sid      = "NeverReadData"
        Effect   = "Deny"
        Action   = ["s3:GetObject", "kms:Decrypt", "secretsmanager:GetSecretValue", "athena:StartQueryExecution", "lambda:InvokeFunction"]
        Resource = "*"
      }
    ]
  })
}

# Security / policy admin: manages keys and reviews policies, can NEVER read data.
resource "aws_iam_role" "security_admin" {
  name                 = "lakehouse-security-admin"
  description          = "Key + policy administration only; explicit deny on data"
  assume_role_policy   = local.trust_this_account
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "security_admin" {
  name = "security-admin-no-data"
  role = aws_iam_role.security_admin.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ManageKeysAndReviewPolicies"
        Effect = "Allow"
        Action = ["kms:DescribeKey", "kms:GetKeyPolicy", "kms:GetKeyRotationStatus", "kms:ListAliases", "kms:ListResourceTags",
        "iam:GetRole", "iam:GetRolePolicy", "iam:ListRoles", "iam:ListRolePolicies", "secretsmanager:DescribeSecret"]
        Resource = "*"
      },
      {
        Sid      = "NeverReadData"
        Effect   = "Deny"
        Action   = ["s3:GetObject", "kms:Decrypt", "secretsmanager:GetSecretValue", "athena:StartQueryExecution", "lambda:InvokeFunction"]
        Resource = "*"
      }
    ]
  })
}
