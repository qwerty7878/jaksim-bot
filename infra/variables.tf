variable "region" {
  description = "AWS 리전"
  type        = string
  default     = "ap-northeast-2"
}

variable "project" {
  description = "리소스 이름 앞에 붙는 프로젝트 이름"
  type        = string
  default     = "daily-study-bot"
}

variable "discord_public_key" {
  description = "디스코드 Developer Portal > General Information > Public Key (공개키라 비밀값은 아님)"
  type        = string
}

variable "discord_webhook_url" {
  description = "미션을 보낼 디스코드 채널의 웹후크 URL (채널 설정 > 연동 > 웹후크)"
  type        = string
  sensitive   = true
}

variable "solvedac_client_id" {
  description = "solved.ac 앱 Client ID (backstage.solved.ac/developer/apps)"
  type        = string
  sensitive   = true
}

variable "solvedac_client_secret" {
  description = "solved.ac 앱 Client Secret"
  type        = string
  sensitive   = true
}

variable "alert_email" {
  description = "AWS 비용 알람을 받을 이메일"
  type        = string
}

variable "gemini_api_key" {
  description = "AI 코드 리뷰용 Gemini API 키 (aistudio.google.com, 결제 연결 없이 무료 등급). 비우면 리뷰 기능이 꺼진다"
  type        = string
  sensitive   = true
  default     = ""
}

variable "gemini_model" {
  description = "코드 리뷰에 쓸 Gemini 모델 이름"
  type        = string
  default     = "gemini-flash-latest"
}

variable "openai_api_key" {
  description = "AI 코드 리뷰용 OpenAI API 키 (platform.openai.com). 비우면 GPT를 쓰지 않는다"
  type        = string
  sensitive   = true
  default     = ""
}

variable "openai_model" {
  description = "코드 리뷰에 쓸 GPT 모델 이름"
  type        = string
  default     = "gpt-6-luna"
}

variable "ai_providers" {
  description = "코드 리뷰 AI 시도 순서 (쉼표로 구분). 앞의 것이 막히면 다음으로 넘어간다"
  type        = string
  default     = "openai,gemini"
}

variable "notion_token" {
  description = "노션 내부 통합 시크릿 (notion.so/profile/integrations). CS 질문 DB에 이 통합을 연결해야 한다. 비우면 CS 미션이 빠진다"
  type        = string
  sensitive   = true
  default     = ""
}

variable "notion_cs_db_id" {
  description = "노션 '백엔드 CS 질문' 데이터베이스 ID"
  type        = string
  default     = "430df3e0b445815aa7e3f7c1590d0e71"
}

variable "discord_app_id" {
  description = "디스코드 Developer Portal > General Information > Application ID (봇 사용자 ID와 같다. 비밀값 아님)"
  type        = string
  default     = ""
}

variable "discord_bot_token_param" {
  description = "봇 토큰을 넣어 둔 SSM 파라미터 이름 (SecureString). 값은 Terraform이 다루지 않는다"
  type        = string
  default     = "/daily-study-bot/discord-bot-token"
}
