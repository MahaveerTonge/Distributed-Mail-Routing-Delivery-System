# Distributed Mail Routing & Delivery System

**Team:** Mahaveer, Sushant, Satwik  
**Course:** CS6650 — Building Scalable Distributed Systems (Fall 2026, Northeastern University)

## Why We Built This
Transactional mail infrastructure (e.g., Amazon SES, SendGrid) sits directly on the critical path of user-facing applications while depending on slow, unreliable downstream SMTP servers and compute-heavy spam filters. Naive synchronous delivery couples client latency and availability to remote mail servers-causing connection exhaustion and silent **"ghost deliveries"** during downstream stalls.

We built a horizontally scalable, fault-tolerant distributed mail routing pipeline in **Go**, **Python**, and **Terraform** on **AWS** to empirically evaluate five core distributed systems tradeoffs: horizontal scaling efficiency, synchronous vs. asynchronous decoupling, crash recovery with idempotency, 2-tier ML compute cascading, and organic circuit-breaker load shedding under traffic spikes.

## Final AWS Architecture
```text
Load Gen (hey + Locust + audit.py)
  └──► AWS Multi-Port ALB (:80 Edge | :8000 AI | :8082 Sink | :9091 Worker)
         │
         ├──► Stateless Go Edge Ingestion (ECS Fargate, 1–6 tasks, 0.25 vCPU / 512 MB)
         │      ├──► Amazon DynamoDB (mail-router-messages: Idempotency + Lamport Version)
         │      └──► Amazon SQS (Main Queue + DLQ, maxReceiveCount=3)
         │
         ├──► Go Delivery Worker Pool (ECS Fargate, 1–6 tasks, 8 goroutines/task + DLQ Consumer)
         │      ├──► Python 2-Tier AI Classifier (1 vCPU / 2 GB Fargate, 200 ms / 5-Fail Breaker)
         │      │      ├── Tier 1: Enron TF-IDF + Logistic Regression (models/tier1.joblib)
         │      │      └── Tier 2: Quantized INT8 DistilBERT ONNX (models/tier2/model_int8.onnx)
         │      └──► Dual-Mode Delivery: Controllable Mock-SMTP Sink / Mailpit (RFC-5322 SMTP)
         │
         └──► Observability: CloudWatch Container Insights + Prometheus + Grafana (3-Service Live)
