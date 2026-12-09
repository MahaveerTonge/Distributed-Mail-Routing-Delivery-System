import os
import time
from fastapi import FastAPI
from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

app = FastAPI(title="AI Mail Classifier")

# Lightweight Tier-1 pre-filter trained at startup (~20ms)
TRAIN_TEXTS = [
    "Win a free prize click now urgent verify your bank account",
    "Limited time offer claim cash reward immediately click link",
    "Congratulations you won lottery send wire transfer now",
    "Your order confirmation receipt is attached thank you",
    "Team standup meeting notes from Thursday attached",
    "Password reset requested for your developer account",
] * 20
TRAIN_LABELS = [1, 1, 1, 0, 0, 0] * 20

vectorizer = TfidfVectorizer()
X = vectorizer.fit_transform(TRAIN_TEXTS)
model = LogisticRegression().fit(X, TRAIN_LABELS)

ARTIFICIAL_DELAY_MS = int(os.getenv("ARTIFICIAL_DELAY_MS", "0"))


class ClassifyRequest(BaseModel):
    subject: str
    body: str


@app.get("/health")
def health():
    return {"status": "ok", "service": "ai-classifier"}


@app.post("/classify")
def classify(req: ClassifyRequest):
    t0 = time.perf_counter()
    if ARTIFICIAL_DELAY_MS > 0:
        time.sleep(ARTIFICIAL_DELAY_MS / 1000.0)

    text = f"{req.subject} {req.body}"
    prob_spam = float(model.predict_proba(vectorizer.transform([text]))[0][1])
    is_spam = prob_spam >= 0.5
    priority = "low" if is_spam else "normal"
    latency_ms = round((time.perf_counter() - t0) * 1000, 3)

    return {
        "spam_score": round(prob_spam, 4),
        "is_spam": is_spam,
        "priority": priority,
        "latency_ms": latency_ms,
    }
