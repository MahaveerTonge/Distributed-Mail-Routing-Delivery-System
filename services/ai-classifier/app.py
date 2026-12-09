"""
FastAPI wrapper around classifier.py.

Endpoints:
  POST /classify  -> score one email (same fields as the base version, plus extras)
  GET  /health    -> liveness check
  GET  /metrics   -> Prometheus metrics
"""
from typing import Optional

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

import classifier

app = FastAPI(title="AI Mail Classifier")

REQUESTS = Counter(
    "classifier_requests_total",
    "Emails classified",
    ["tier", "label", "priority"],
)
LATENCY = Histogram(
    "classifier_inference_seconds",
    "Time to classify one email",
    ["tier"],
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0),
)
UNCLEAR = Counter(
    "classifier_unclear_total",
    "Emails in the unclear band (sent to Tier 2 when it exists)",
)


class ClassifyRequest(BaseModel):
    subject: str
    body: str
    message_id: Optional[str] = None  # passed through for tracing
    trace_id: Optional[str] = None


@app.get("/health")
def health():
    return {"status": "ok", "service": "ai-classifier",
            "model_version": classifier.MODEL_VERSION}


@app.get("/metrics")
def metrics():
    # Plain route (not app.mount) so /metrics answers directly
    # instead of redirecting to /metrics/.
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/classify")
def classify(req: ClassifyRequest):
    result = classifier.classify(req.subject, req.body)

    tier = str(result["tier_used"])
    REQUESTS.labels(tier=tier,
                    label="spam" if result["is_spam"] else "ham",
                    priority=result["priority"]).inc()
    LATENCY.labels(tier=tier).observe(result["latency_ms"] / 1000.0)
    if result["unclear"]:
        UNCLEAR.inc()

    result["message_id"] = req.message_id
    return result
