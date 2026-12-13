output "edge_async_url" {
  value = "http://${aws_lb.main.dns_name}/v1/messages"
}

output "edge_sync_url" {
  value = "http://${aws_lb.main.dns_name}/v1/messages/sync"
}

output "edge_metrics_url" {
  value = "http://${aws_lb.main.dns_name}/metrics"
}

output "mock_smtp_stats_url" {
  value = "http://${aws_lb.main.dns_name}:8082/stats"
}

output "mock_smtp_config_url" {
  value = "http://${aws_lb.main.dns_name}:8082/config"
}

output "ai_health_url" {
  value = "http://${aws_lb.main.dns_name}:8000/health"
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "sqs_main_queue_url" {
  value = aws_sqs_queue.main.url
}

output "dynamodb_table_name" {
  value = aws_dynamodb_table.messages.name
}

output "ecr_repositories" {
  value = { for k, v in aws_ecr_repository.services : k => v.repository_url }
}
output "alb_dns_name" {
  value = aws_lb.main.dns_name
}

output "worker_metrics_url" {
  value = "http://${aws_lb.main.dns_name}:9091/metrics"
}

output "ai_metrics_url" {
  value = "http://${aws_lb.main.dns_name}:8000/metrics"
}