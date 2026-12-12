locals {
  trail_name   = "lakehouse-trail"
  trail_arn    = "arn:aws:cloudtrail:${var.region}:${local.account_id}:trail/${local.trail_name}"
  trail_bucket = "lakehouse-cloudtrail-${local.suffix}"
}

module "trail_logs" {
  source        = "../../modules/secure-bucket"
  name          = local.trail_bucket
  force_destroy = true
  extra_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AWSCloudTrailAclCheck"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:GetBucketAcl"
        Resource  = "arn:aws:s3:::${local.trail_bucket}"
        Condition = { StringEquals = { "aws:SourceArn" = local.trail_arn } }
      },
      {
        Sid       = "AWSCloudTrailWrite"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "arn:aws:s3:::${local.trail_bucket}/AWSLogs/${local.account_id}/*"
        Condition = {
          StringEquals = {
            "s3:x-amz-acl"  = "bucket-owner-full-control"
            "aws:SourceArn" = local.trail_arn
          }
        }
      }
    ]
  })
}

resource "aws_cloudtrail" "main" {
  name                          = local.trail_name
  s3_bucket_name                = module.trail_logs.id
  is_multi_region_trail         = false # new experience: no multi-Region features
  include_global_service_events = false
  enable_log_file_validation    = true # tamper detection (threat model: repudiation)
  depends_on                    = [module.trail_logs]

  # Step 5B. Advanced selectors replace the default, so management events must be listed explicitly.
  advanced_event_selector {
    name = "All management events (same as before)"
    field_selector {
      field  = "eventCategory"
      equals = ["Management"]
    }
  }

  advanced_event_selector {
    name = "Detokenize Lambda invocations (who called, when)"
    field_selector {
      field  = "eventCategory"
      equals = ["Data"]
    }
    field_selector {
      field  = "resources.type"
      equals = ["AWS::Lambda::Function"]
    }
    field_selector {
      field  = "resources.ARN"
      equals = [aws_lambda_function.detokenize.arn]
    }
  }
}

# Empty secret "container". The VALUE is added via CLI so it never lands in Terraform state.
resource "aws_secretsmanager_secret" "protegrity" {
  name                    = "lakehouse/protegrity-dev"
  description             = "Protegrity AI Developer Edition credentials (dev)"
  kms_key_id              = aws_kms_key.data.arn
  recovery_window_in_days = 7
}
