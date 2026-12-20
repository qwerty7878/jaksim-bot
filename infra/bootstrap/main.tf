# 한 번만 실행하는 기반 리소스. 본 인프라(infra/)보다 먼저 만든다.
#  1) Terraform state를 보관할 S3 버킷
#  2) GitHub Actions가 장기 액세스 키 없이 AWS에 들어오기 위한 OIDC 연결과 배포 역할
# 이 폴더의 state는 위 1)의 버킷에 key daily-study-bot/bootstrap.tfstate 로 둔다 (init 방법은 backend 블록 주석).

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # terraform init -backend-config="bucket=daily-study-bot-tfstate-<계정ID>" -backend-config="key=daily-study-bot/bootstrap.tfstate" -backend-config="region=ap-northeast-2" -backend-config="encrypt=true" -backend-config="use_lockfile=true"
  backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = var.project, Stack = "bootstrap" }
  }
}

variable "region" {
  type    = string
  default = "ap-northeast-2"
}

variable "project" {
  type    = string
  default = "daily-study-bot"
}

variable "github_repo" {
  description = "배포를 허용할 깃허브 저장소 (예: qwerty7878/daily-study-bot)"
  type        = string
}

variable "github_oidc_sub_prefix" {
  description = "저장소의 OIDC sub 접두사. immutable subject를 쓰면 gh api repos/<저장소>/actions/oidc/customization/sub 의 sub_claim_prefix 값을 넣는다. 비우면 repo:<github_repo>"
  type        = string
  default     = null
}

data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
  functions  = ["${var.project}-discord-handler", "${var.project}-scheduler-jobs"]
  oidc_sub   = "${coalesce(var.github_oidc_sub_prefix, "repo:${var.github_repo}")}:environment:production"
}

# ── 1. state 버킷 ──
resource "aws_s3_bucket" "tfstate" {
  bucket = "${var.project}-tfstate-${local.account_id}"
  lifecycle {
    prevent_destroy = true # state를 실수로 지우면 인프라를 Terraform으로 관리할 수 없게 된다
  }
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration {
    status = "Enabled" # state가 깨져도 이전 버전으로 되돌린다
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # state에는 비밀값이 평문으로 들어 있다
    }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    id     = "old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90 # 오래된 state 버전은 90일 뒤 삭제 (비용·노출 줄이기)
    }
  }
}

# ── 2. GitHub Actions OIDC ──
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  # AWS가 GitHub 인증서는 자체 신뢰 저장소로 검증하므로 이 값은 형식상 필요하다
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

data "aws_iam_policy_document" "deploy_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    # 이 저장소의 production 환경(배포 브랜치는 main만 허용)에서 돈 잡만 역할을 받는다
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.oidc_sub]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "${var.project}-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.deploy_trust.json
  max_session_duration = 3600
}

# 최소 권한: 두 Lambda의 코드 교체만. 설정·환경변수·IAM은 못 바꾼다.
data "aws_iam_policy_document" "deploy" {
  statement {
    actions = [
      "lambda:UpdateFunctionCode",
      "lambda:GetFunction",
      "lambda:GetFunctionConfiguration",
    ]
    resources = [for f in local.functions : "arn:aws:lambda:${var.region}:${local.account_id}:function:${f}"]
  }
}

resource "aws_iam_role_policy" "deploy" {
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

output "tfstate_bucket" {
  value = aws_s3_bucket.tfstate.bucket
}

output "deploy_role_arn" {
  description = "깃허브 저장소 Settings > Secrets and variables > Actions > Variables 에 AWS_DEPLOY_ROLE_ARN 으로 넣는다"
  value       = aws_iam_role.deploy.arn
}
