variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "mail-router"
}

variable "edge_desired_count" {
  description = "Number of stateless Go edge-ingestion Fargate tasks (scale 1, 2, 4, 6 for Exp 1)"
  type        = number
  default     = 2
}

variable "worker_desired_count" {
  description = "Number of Go delivery-worker Fargate tasks"
  type        = number
  default     = 2
}

variable "worker_concurrency" {
  description = "Concurrent SQS poller goroutines per delivery-worker task"
  type        = number
  default     = 8
}

variable "ai_desired_count" {
  description = "Number of Python ai-classifier Fargate tasks (set 0 to test circuit breaker)"
  type        = number
  default     = 1
}

variable "ai_artificial_delay_ms" {
  description = "Simulated Tier-2 transformer inference latency in ms (e.g., 0, 35, or 300 to trip 200ms breaker)"
  type        = number
  default     = 0
}

variable "mock_smtp_delay_ms" {
  description = "Initial simulated downstream SMTP delay in ms (also tunable live via POST :8082/config)"
  type        = number
  default     = 50
}

variable "delivery_mode" {
  description = "Delivery worker target mode: http (mock-smtp) or smtp"
  type        = string
  default     = "http"
}