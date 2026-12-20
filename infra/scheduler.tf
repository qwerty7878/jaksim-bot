# ── 정해진 시간 작업: scheduler-jobs Lambda + EventBridge Scheduler ──

locals {
  scheduler_name = "${var.project}-scheduler-jobs"
}

resource "aws_cloudwatch_log_group" "scheduler_jobs" {
  name              = "/aws/lambda/${local.scheduler_name}"
  retention_in_days = 14
}

data "archive_file" "scheduler_jobs" {
  type        = "zip"
  source_dir  = "${path.module}/../build/scheduler_jobs"
  output_path = "${path.module}/../build/scheduler_jobs.zip"
}

resource "aws_lambda_function" "scheduler_jobs" {
  function_name    = local.scheduler_name
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "handler.handler"
  filename         = data.archive_file.scheduler_jobs.output_path
  source_code_hash = data.archive_file.scheduler_jobs.output_base64sha256
  timeout          = 120 # 사용자 수 × solved.ac 호출 3~6번
  memory_size      = 256

  environment {
    variables = {
      TABLE_NAME             = aws_dynamodb_table.main.name
      DISCORD_WEBHOOK_URL    = var.discord_webhook_url
      SOLVEDAC_CLIENT_ID     = var.solvedac_client_id
      SOLVEDAC_CLIENT_SECRET = var.solvedac_client_secret
      NOTION_TOKEN           = var.notion_token
      NOTION_CS_DB_ID        = var.notion_cs_db_id
      OPENAI_API_KEY         = var.openai_api_key # 직무 면접 질문 생성
      OPENAI_MODEL           = var.openai_model
      GEMINI_API_KEY         = var.gemini_api_key
      GEMINI_MODEL           = var.gemini_model
      AI_PROVIDERS           = var.ai_providers
      DISCORD_APP_ID         = var.discord_app_id
      DISCORD_BOT_TOKEN_PARAM = var.discord_bot_token_param
    }
  }

  depends_on = [aws_cloudwatch_log_group.scheduler_jobs]
}

# EventBridge Scheduler가 Lambda를 부를 수 있게 하는 역할
data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.project}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

data "aws_iam_policy_document" "scheduler_invoke" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.scheduler_jobs.arn]
  }
}

resource "aws_iam_role_policy" "scheduler_invoke" {
  name   = "invoke-scheduler-jobs"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler_invoke.json
}

# 매일 오전 8시 (한국 시간)
resource "aws_scheduler_schedule" "morning" {
  name                         = "${var.project}-morning"
  schedule_expression          = "cron(0 8 * * ? *)"
  schedule_expression_timezone = "Asia/Seoul"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.scheduler_jobs.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "morning" })

    retry_policy {
      maximum_retry_attempts = 2
    }
  }
}

# 매일 밤 10시: 미션이 남은 사람에게만 리마인드
resource "aws_scheduler_schedule" "evening" {
  name                         = "${var.project}-evening"
  schedule_expression          = "cron(0 22 * * ? *)"
  schedule_expression_timezone = "Asia/Seoul"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.scheduler_jobs.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "evening" })
  }
}

# 매일 0시 5분: 어제 미션 판정 + 연속 기록 + 결과 요약
resource "aws_scheduler_schedule" "judge" {
  name                         = "${var.project}-judge"
  schedule_expression          = "cron(5 0 * * ? *)"
  schedule_expression_timezone = "Asia/Seoul"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.scheduler_jobs.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "judge" })
  }
}

# ── 매주 월요일 09:07: 비활동 스터디 경고·정리 ──
resource "aws_scheduler_schedule" "weekly" {
  name                         = "${var.project}-weekly"
  schedule_expression          = "cron(7 9 ? * MON *)"
  schedule_expression_timezone = "Asia/Seoul"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.scheduler_jobs.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "weekly" })
  }
}

# ── 매일 07:40: 직군 라운지에 기술 블로그 새 글 (아침 미션 전에) ──
resource "aws_scheduler_schedule" "feed" {
  name                         = "${var.project}-feed"
  schedule_expression          = "cron(40 7 * * ? *)"
  schedule_expression_timezone = "Asia/Seoul"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.scheduler_jobs.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "feed" })
  }
}
