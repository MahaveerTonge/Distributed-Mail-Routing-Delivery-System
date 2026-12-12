# Distributed Mail Routing & Delivery System

**Team:** Mahaveer, Sushant, Satwik | **Course:** CS6650 Building Scalable Distributed Systems (Fall 2026)

## Why We Built This
Transactional mail infrastructure (e.g., Amazon SES, SendGrid) sits directly on the critical path of user-facing applications while depending on slow, unreliable downstream SMTP servers. Naive synchronous delivery couples client latency and availability to remote mail servers—causing connection exhaustion and silent "ghost deliveries" during downstream stalls. We built a horizontally scalable, fault-tolerant distributed mail routing pipeline in **Go**, **Python**, and **Terraform** on **AWS** to empirically measure four core distributed systems tradeoffs: horizontal scaling efficiency, synchronous vs. asynchronous decoupling, crash recovery with idempotency, and isolated ML inference behind circuit breakers.

## Final AWS Architecture
```text
Load Gen (hey) ──► AWS ALB (:80 / :8000 / :8082)
                      │
                      ├──► Stateless Go Edge Ingestion (ECS Fargate, 1–6 tasks)
                      │         ├──► Amazon DynamoDB (mail-router-messages: Idempotency + Lamport Version)
                      │         └──► Amazon SQS (Main Queue + Dead-Letter Queue, maxReceiveCount=3)
                      │
                      ├──► Go Delivery Worker Pool (ECS Fargate, 1–6 tasks, 8 goroutines/task)
                      │         ├──► Python FastAPI AI Classifier (200 ms Timeout + Circuit Breaker)
                      │         └──► Controllable Mock-SMTP Sink / Mailpit (Real RFC-5322 SMTP Demo)
                      │
                      └──► Observability: CloudWatch Container Insights + Prometheus + Grafana
