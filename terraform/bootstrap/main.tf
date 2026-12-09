# Bootstrap: creates the S3 bucket that stores Terraform state for envs/dev.
# This stack keeps its OWN state locally (chicken-and-egg). Do not delete terraform.tfstate here.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = "us-east-2"
  default_tags {
    tags = {
      Project   = "secure-lakehouse"
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}

data "aws_caller_identity" "me" {}

module "state_bucket" {
  source        = "../modules/secure-bucket"
  name          = "lakehouse-tfstate-${data.aws_caller_identity.me.account_id}-us-east-2"
  force_destroy = true # project teardown convenience; prod: false
}

output "state_bucket" {
  value = module.state_bucket.id
}
