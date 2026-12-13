locals {
  services = toset([
    "edge-ingestion",
    "delivery-worker",
    "mock-smtp",
    "ai-classifier",
  ])
}

resource "aws_ecr_repository" "services" {
  for_each             = local.services
  name                 = "${var.project_name}/${each.key}"
  image_tag_mutability = "MUTABLE"
  force_delete         = true
}

resource "aws_sqs_queue" "dlq" {
  name                      = "${var.project_name}-dlq"
  message_retention_seconds = 86400
}

resource "aws_sqs_queue" "main" {
  name                       = "${var.project_name}-main-queue"
  visibility_timeout_seconds = 15
  message_retention_seconds  = 86400
  receive_wait_time_seconds  = 5

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_dynamodb_table" "messages" {
  name         = "${var.project_name}-messages"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "message_id"

  attribute {
    name = "message_id"
    type = "S"
  }
}