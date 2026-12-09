"""
Tier 1 spam classifier: TF-IDF + Logistic Regression.

Trains on the Enron-Spam dataset (real emails labeled spam/ham),
saves the model to models/tier1.joblib, and prints:
  1. accuracy on the test set
  2. how many emails land in the "unclear" band (these go to Tier 2)
  3. how long one prediction takes (what the service will see)

Run:  python train_tier1.py
"""
import os
import time

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from sklearn.pipeline import Pipeline

# Emails with a spam probability between these two cutoffs are "unclear"
# and get sent to the heavy Tier 2 model. Widening this band = more CPU load.
LOW_CUTOFF = 0.2
HIGH_CUTOFF = 0.8

MODEL_PATH = "models/tier1.joblib"


def load_data():
    """Download Enron-Spam from Hugging Face. label: 1 = spam, 0 = ham."""
    from datasets import load_dataset

    ds = load_dataset("SetFit/enron_spam")
    train, test = ds["train"], ds["test"]
    return train["text"], train["label"], test["text"], test["label"]


def build_model():
    # One Pipeline object = vectorizer + classifier saved together,
    # so the service only has to load a single file.
    return Pipeline([
        ("tfidf", TfidfVectorizer(
            lowercase=True,
            ngram_range=(1, 2),   # single words and word pairs
            min_df=2,             # ignore words seen only once
            max_features=50_000,  # cap vocabulary size
            sublinear_tf=True,
        )),
        ("clf", LogisticRegression(max_iter=1000)),
    ])


def main():
    X_train, y_train, X_test, y_test = load_data()
    print(f"Train emails: {len(X_train):,}  |  Test emails: {len(X_test):,}")

    model = build_model()
    t0 = time.perf_counter()
    model.fit(X_train, y_train)
    print(f"Training took {time.perf_counter() - t0:.1f} s\n")

    # 1. Accuracy
    print(classification_report(y_test, model.predict(X_test),
                                target_names=["ham", "spam"], digits=3))

    # 2. How many emails would be routed to Tier 2
    probs = model.predict_proba(X_test)[:, 1]
    unclear = np.mean((probs > LOW_CUTOFF) & (probs < HIGH_CUTOFF))
    print(f"Unclear band ({LOW_CUTOFF}-{HIGH_CUTOFF}): {unclear:.1%} of emails -> Tier 2\n")

    # 3. Latency: one email at a time (how the service will call it)
    sample = list(X_test[:500])
    t0 = time.perf_counter()
    for text in sample:
        model.predict_proba([text])
    single_ms = (time.perf_counter() - t0) * 1000 / len(sample)

    # Latency in a batch of 500 (best case)
    t0 = time.perf_counter()
    model.predict_proba(sample)
    batch_ms = (time.perf_counter() - t0) * 1000 / len(sample)

    print(f"Latency one-at-a-time: {single_ms:.3f} ms/email")
    print(f"Latency batched:       {batch_ms:.3f} ms/email")

    # TfidfVectorizer keeps a list of every word it threw away (stop_words_).
    # With word pairs that list can be hundreds of MB, and the model doesn't
    # need it to predict, so drop it before saving.
    tfidf = model.named_steps["tfidf"]
    if hasattr(tfidf, "stop_words_"):
        tfidf.stop_words_ = None

    os.makedirs("models", exist_ok=True)
    joblib.dump(model, MODEL_PATH, compress=3)
    size_mb = os.path.getsize(MODEL_PATH) / 1e6
    print(f"Model file size: {size_mb:.1f} MB")
    print(f"\nSaved model to {MODEL_PATH}")


if __name__ == "__main__":
    main()
