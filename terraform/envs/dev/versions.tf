terraform {
  required_version = ">= 1.10"
  required_providers {
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.8"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  # Partial backend config: values come from backend.hcl (git-ignored, contains account ID).
  backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "secure-lakehouse"
      Env       = "dev"
      ManagedBy = "terraform"
    }
  }
}
