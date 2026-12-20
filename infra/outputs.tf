output "discord_interactions_url" {
  description = "디스코드 Developer Portal > General Information > Interactions Endpoint URL 에 넣을 주소"
  value       = aws_lambda_function_url.discord_handler.function_url
}

output "scheduler_function_name" {
  value = aws_lambda_function.scheduler_jobs.function_name
}

output "table_name" {
  value = aws_dynamodb_table.main.name
}

output "github_webhook_url" {
  description = "백준허브 저장소 웹훅 Payload URL (/깃허브 명령도 같은 주소를 안내한다)"
  value       = "${aws_lambda_function_url.discord_handler.function_url}github"
}
