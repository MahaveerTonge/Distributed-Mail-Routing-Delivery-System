resource "aws_ecs_cluster" "main" {
  name = "${var.project_name}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "services" {
  for_each          = local.services
  name              = "/ecs/${var.project_name}/${each.key}"
  retention_in_days = 7
}

# =========================================================
# 1. Edge Ingestion (Go/Gin — Async + Sync + /metrics)
# =========================================================
resource "aws_ecs_task_definition" "edge" {
  family                   = "${var.project_name}-edge-ingestion"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = data.aws_iam_role.lab_role.arn
  task_role_arn            = data.aws_iam_role.lab_role.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "edge-ingestion"
      image     = "${aws_ecr_repository.services["edge-ingestion"].repository_url}:latest"
      essential = true
      portMappings = [
        { containerPort = 8080, protocol = "tcp" }
      ]
      environment = [
        { name = "AWS_REGION", value = var.aws_region },
        { name = "DYNAMODB_TABLE", value = aws_dynamodb_table.messages.name },
        { name = "SQS_QUEUE_URL", value = aws_sqs_queue.main.url },
        { name = "MOCK_SMTP_URL", value = "http://${aws_lb.main.dns_name}:8082" },
        { name = "PORT", value = "8080" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.services["edge-ingestion"].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "edge" {
  name                 = "${var.project_name}-edge-ingestion"
  cluster              = aws_ecs_cluster.main.id
  task_definition      = aws_ecs_task_definition.edge.arn
  desired_count        = var.edge_desired_count
  launch_type          = "FARGATE"
  force_new_deployment = true

  network_configuration {
    subnets          = data.aws_subnets.public.ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.edge.arn
    container_name   = "edge-ingestion"
    container_port   = 8080
  }

  depends_on = [aws_lb_listener.edge]
}

# =========================================================
# 2. Mock SMTP Benchmark Sink (1 single authoritative task)
# =========================================================
resource "aws_ecs_task_definition" "mock_smtp" {
  family                   = "${var.project_name}-mock-smtp"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = data.aws_iam_role.lab_role.arn
  task_role_arn            = data.aws_iam_role.lab_role.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "mock-smtp"
      image     = "${aws_ecr_repository.services["mock-smtp"].repository_url}:latest"
      essential = true
      portMappings = [
        { containerPort = 8082, protocol = "tcp" }
      ]
      environment = [
        { name = "DELAY_MS", value = tostring(var.mock_smtp_delay_ms) }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.services["mock-smtp"].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "mock_smtp" {
  name                 = "${var.project_name}-mock-smtp"
  cluster              = aws_ecs_cluster.main.id
  task_definition      = aws_ecs_task_definition.mock_smtp.arn
  desired_count        = 1
  launch_type          = "FARGATE"
  force_new_deployment = true

  network_configuration {
    subnets          = data.aws_subnets.public.ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.mock_smtp.arn
    container_name   = "mock-smtp"
    container_port   = 8082
  }

  depends_on = [aws_lb_listener.mock_smtp]
}

# =========================================================
# 3. AI Spam/Priority Classifier (Python FastAPI)
# =========================================================
resource "aws_ecs_task_definition" "ai" {
  family                   = "${var.project_name}-ai-classifier"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "1024"
  memory                   = "2048"
  execution_role_arn       = data.aws_iam_role.lab_role.arn
  task_role_arn            = data.aws_iam_role.lab_role.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "ai-classifier"
      image     = "${aws_ecr_repository.services["ai-classifier"].repository_url}:latest"
      essential = true
      portMappings = [
        { containerPort = 8000, protocol = "tcp" }
      ]
      environment = [
        { name = "ARTIFICIAL_DELAY_MS", value = tostring(var.ai_artificial_delay_ms) },
  	{ name = "TIER2_THREADS", value = "1" },
  	{ name = "LOW_CUTOFF", value = "0.2" },
  	{ name = "HIGH_CUTOFF", value = "0.8" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.services["ai-classifier"].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "ai" {
  name                 = "${var.project_name}-ai-classifier"
  cluster              = aws_ecs_cluster.main.id
  task_definition      = aws_ecs_task_definition.ai.arn
  desired_count        = var.ai_desired_count
  launch_type          = "FARGATE"
  health_check_grace_period_seconds = 60
  force_new_deployment = true

  network_configuration {
    subnets          = data.aws_subnets.public.ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.ai.arn
    container_name   = "ai-classifier"
    container_port   = 8000
  }

  depends_on = [aws_lb_listener.ai]
}

# =========================================================
# 4. Delivery Worker Pool (SQS + DLQ + Circuit Breaker)
# =========================================================
resource "aws_ecs_task_definition" "worker" {
  family                   = "${var.project_name}-delivery-worker"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = data.aws_iam_role.lab_role.arn
  task_role_arn            = data.aws_iam_role.lab_role.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "delivery-worker"
      image     = "${aws_ecr_repository.services["delivery-worker"].repository_url}:latest"
      essential = true
      portMappings = [
        { containerPort = 9091, protocol = "tcp" }
      ]
      environment = [
        { name = "AWS_REGION", value = var.aws_region },
        { name = "DYNAMODB_TABLE", value = aws_dynamodb_table.messages.name },
        { name = "SQS_QUEUE_URL", value = aws_sqs_queue.main.url },
        { name = "SQS_DLQ_URL", value = aws_sqs_queue.dlq.url },
        { name = "DELIVERY_MODE", value = var.delivery_mode },
        { name = "MOCK_SMTP_URL", value = "http://${aws_lb.main.dns_name}:8082" },
        { name = "AI_CLASSIFIER_URL", value = "http://${aws_lb.main.dns_name}:8000" },
        { name = "WORKER_CONCURRENCY", value = tostring(var.worker_concurrency) },
        { name = "METRICS_PORT", value = "9091" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.services["delivery-worker"].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "worker" {
  name                 = "${var.project_name}-delivery-worker"
  cluster              = aws_ecs_cluster.main.id
  task_definition      = aws_ecs_task_definition.worker.arn
  desired_count        = var.worker_desired_count
  launch_type          = "FARGATE"
  force_new_deployment = true

  network_configuration {
    subnets          = data.aws_subnets.public.ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = true
  }
load_balancer {
  target_group_arn = aws_lb_target_group.worker.arn
  container_name   = "delivery-worker"
  container_port   = 9091
}

depends_on = [aws_lb_listener.worker]
}