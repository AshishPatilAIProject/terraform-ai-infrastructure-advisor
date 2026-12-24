terraform {
  required_version = ">= 1.12, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State lives in this project's own private, versioned S3 bucket (created by
  # infra/state-bucket/), separate from every other stack in the account.
  # Everything this project creates is in it, so `terraform destroy` here removes
  # all of it and nothing else. Bucket and key are kept out of git: they come from
  # backend.hcl (git-ignored), see backend.hcl.example:
  #   terraform init -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.aws_account_id]

  default_tags {
    tags = {
      Project   = "terraform-ai-infrastructure-advisor"
      ManagedBy = "terraform"
    }
  }
}
