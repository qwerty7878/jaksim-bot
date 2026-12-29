locals {
  handler_name = "${var.project}-discord-handler"
}

# ── 저장소: 테이블 1개 (PK/SK 설계는 기획서 '데이터 설계' 참고) ──
resource "aws_dynamodb_table" "main" {
  name         = var.project
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  # 1회용 녹음 링크 토큰 등 만료되는 항목용
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }
}

# ── Lambda 실행 권한 ──
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.project}-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "lambda_dynamodb" {
  statement {
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
      "dynamodb:Scan",
    ]
    resources = [aws_dynamodb_table.main.arn]
  }
}

resource "aws_iam_role_policy" "lambda_dynamodb" {
  name   = "dynamodb-access"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda_dynamodb.json
}

# discord-handler가 자기 자신을 비동기로 다시 부를 수 있게 (3초 제한 회피용)
resource "aws_iam_role_policy" "lambda_self_invoke" {
  name = "self-invoke-discord-handler"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.discord_handler.arn
    }]
  })
}

# 봇 토큰은 Terraform이 아니라 SSM Parameter Store(SecureString)에 둔다 -> tfstate에 남지 않는다.
#   aws ssm put-parameter --name /daily-study-bot/discord-bot-token --type SecureString --value "$TOKEN"
# Lambda는 이 파라미터 하나만 읽을 수 있다.
data "aws_caller_identity" "me" {}

resource "aws_iam_role_policy" "lambda_bot_token" {
  name = "read-discord-bot-token"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.me.account_id}:parameter${var.discord_bot_token_param}"
      },
      {
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = "*"
        Condition = { StringEquals = { "kms:ViaService" = "ssm.${var.region}.amazonaws.com" } }
      },
    ]
  })
}

# ── 로그: 기본값(영구 보관) 대신 14일만 보관 ──
resource "aws_cloudwatch_log_group" "discord_handler" {
  name              = "/aws/lambda/${local.handler_name}"
  retention_in_days = 14
}

# ── discord-handler Lambda ──
data "archive_file" "discord_handler" {
  type        = "zip"
  source_dir  = "${path.module}/../build/discord_handler"
  output_path = "${path.module}/../build/discord_handler.zip"
}

resource "aws_lambda_function" "discord_handler" {
  function_name    = local.handler_name
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "handler.handler"
  filename         = data.archive_file.discord_handler.output_path
  source_code_hash = data.archive_file.discord_handler.output_base64sha256
  timeout          = 90 # AI 코드 리뷰가 비동기로 이 함수에서 돈다 (Gemini 최대 50초 대기)
  memory_size      = 1024 # 48MP HEIC 인증 사진을 줄이는 데 600MB쯤 쓴다. CPU도 같이 늘어나 첫 실행이 빨라진다

  environment {
    variables = {
      DISCORD_PUBLIC_KEY     = var.discord_public_key
      DISCORD_WEBHOOK_URL    = var.discord_webhook_url # 깃허브 커밋 시 미션 메시지 수정용
      TABLE_NAME             = aws_dynamodb_table.main.name
      SOLVEDAC_CLIENT_ID     = var.solvedac_client_id
      SOLVEDAC_CLIENT_SECRET = var.solvedac_client_secret
      GEMINI_API_KEY         = var.gemini_api_key
      GEMINI_MODEL           = var.gemini_model
      OPENAI_API_KEY         = var.openai_api_key
      OPENAI_MODEL           = var.openai_model
      AI_PROVIDERS           = var.ai_providers
      NOTION_TOKEN           = var.notion_token
      NOTION_CS_DB_ID        = var.notion_cs_db_id
      DISCORD_APP_ID         = var.discord_app_id
      DISCORD_BOT_TOKEN_PARAM = var.discord_bot_token_param
    }
  }

  depends_on = [aws_cloudwatch_log_group.discord_handler]
}

# ── 외부(디스코드)에서 부를 주소: API Gateway 대신 함수 URL ──
resource "aws_lambda_function_url" "discord_handler" {
  function_name      = aws_lambda_function.discord_handler.function_name
  authorization_type = "NONE" # 인증은 코드에서 디스코드 서명으로 한다
}

# 함수 URL 공개 호출에는 InvokeFunctionUrl + InvokeFunction 두 권한이 모두 필요하다.
# InvokeFunction(--invoked-via-function-url 조건)은 현재 CLI로 추가해 두었다:
#   aws lambda add-permission --function-name daily-study-bot-discord-handler \
#     --statement-id AllowInvokeViaFunctionUrl --action lambda:InvokeFunction \
#     --principal '*' --invoked-via-function-url
# TODO: AWS 프로바이더가 invoked_via_function_url 인자를 지원하면 여기로 옮긴다.
resource "aws_lambda_permission" "discord_handler_url" {
  statement_id           = "AllowPublicFunctionUrl"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.discord_handler.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

# ── 비용 알람: 이 프로젝트 태그가 붙은 리소스 비용만, 월 $1의 80% 초과 시 메일 ──
# 콘솔 Billing > 비용 할당 태그에서 'Project' 태그를 활성화해야 집계된다.
resource "aws_budgets_budget" "monthly" {
  name         = "${var.project}-monthly"
  budget_type  = "COST"
  limit_amount = "1"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = [format("user:Project$%s", var.project)]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
