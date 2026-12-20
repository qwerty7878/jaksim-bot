terraform {
  required_version = ">= 1.10" # S3 기본 잠금(use_lockfile)이 1.10부터

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }

  # state는 S3에 둔다. 버킷 이름 등은 backend.hcl 로 넣는다 (bootstrap/ 출력값 참고).
  #   terraform init -migrate-state -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project = var.project
    }
  }
}
