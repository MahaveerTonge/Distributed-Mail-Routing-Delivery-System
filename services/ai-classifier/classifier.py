"""
Core classifier logic, kept separate from FastAPI so it can be tested
on its own and reused (e.g. inline inside a worker for Exp 4).

Flow for one email:
  1. Tier 1 (TF-IDF + LR) gives a spam probability.
  2. If the score is in the unclear band, Tier 2 is asked (when available).
  3. Keyword rules decide priority.
"""
import os
import time

import joblib

MODEL_PATH = os.getenv("MODEL_PATH", "models/tier1.joblib")
LOW_CUTOFF = float(os.getenv("LOW_CUTOFF", "0.2"))
HIGH_CUTOFF = float(os.getenv("HIGH_CUTOFF", "0.8"))

# Simulated extra work per email, for testing before Tier 2 exists.
#   ARTIFICIAL_DELAY_MS: waits (slow, but CPU stays idle)
#   ARTIFICIAL_CPU_MS:   busy-loops (slow AND uses CPU -> can trigger autoscaling)
ARTIFICIAL_DELAY_MS = int(os.getenv("ARTIFICIAL_DELAY_MS", "0"))
ARTIFICIAL_CPU_MS = int(os.getenv("ARTIFICIAL_CPU_MS", "0"))

HIGH_PRIORITY_WORDS = (
    "password reset", "reset your password", "verification code",
    "one-time code", "otp", "security alert", "sign-in attempt",
    "invoice", "receipt", "payment failed", "order confirmation",
)
LOW_PRIORITY_WORDS = (
    "unsubscribe", "newsletter", "% off", "promo", "limited time offer", "sale ends",
)


def _load_tier1():
    """Load the trained model; fall back to a tiny toy model if it's missing."""
    if os.path.exists(MODEL_PATH):
        return joblib.load(MODEL_PATH), "tier1-enron"

    print(f"WARNING: {MODEL_PATH} not found, using toy model")
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    texts = [
        "Win a free prize click now urgent verify your bank account",
        "Limited time offer claim cash reward immediately click link",
        "Congratulations you won lottery send wire transfer now",
        "Your order confirmation receipt is attached thank you",
        "Team standup meeting notes from Thursday attached",
        "Password reset requested for your developer account",
    ] * 20
    labels = [1, 1, 1, 0, 0, 0] * 20
    model = Pipeline([("tfidf", TfidfVectorizer()), ("clf", LogisticRegression())])
    return model.fit(texts, labels), "tier1-toy"


TIER1, MODEL_VERSION = _load_tier1()
try:
    import tier2
    TIER2 = tier2.load()
except ImportError:  # onnxruntime/tokenizers not installed
    TIER2 = None


def _burn_cpu(ms):
    end = time.perf_counter() + ms / 1000.0
    x = 0
    while time.perf_counter() < end:
        x += 1


def priority_for(text, is_spam):
    if is_spam:
        return "low"
    lowered = text.lower()
    if any(w in lowered for w in HIGH_PRIORITY_WORDS):
        return "high"
    if any(w in lowered for w in LOW_PRIORITY_WORDS):
        return "low"
    return "normal"


def classify(subject, body):
    t0 = time.perf_counter()
    if ARTIFICIAL_DELAY_MS > 0:
        time.sleep(ARTIFICIAL_DELAY_MS / 1000.0)
    if ARTIFICIAL_CPU_MS > 0:
        _burn_cpu(ARTIFICIAL_CPU_MS)

    text = f"{subject} {body}"
    score = float(TIER1.predict_proba([text])[0][1])
    tier_used = 1

    unclear = LOW_CUTOFF < score < HIGH_CUTOFF
    if unclear and TIER2 is not None:
        score = TIER2(text)
        tier_used = 2

    is_spam = score >= 0.5
    return {
        "spam_score": round(score, 4),
        "is_spam": is_spam,
        "priority": priority_for(text, is_spam),
        "tier_used": tier_used,
        "unclear": unclear,
        "model_version": MODEL_VERSION,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
    }
