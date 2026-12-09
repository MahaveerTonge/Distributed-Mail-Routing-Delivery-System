"""
Check the exported Tier 2 ONNX models: accuracy + speed on real Enron emails.
Uses the same tier2.py code the service runs (no PyTorch needed).

Run in the main venv:  python eval_tier2.py
"""
import time

import numpy as np
import onnxruntime as ort
from datasets import load_dataset

import tier2

N_ACC = 300   # emails for accuracy
N_LAT = 100   # emails for latency


def batch_probs(t2, texts):
    """Score several emails in one model call (padding to the same length)."""
    tok = t2.tok
    tok.enable_padding()
    encs = tok.encode_batch(texts)
    tok.no_padding()
    ids = np.array([e.ids for e in encs], dtype=np.int64)
    mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
    logits = t2.sess.run(None, {"input_ids": ids, "attention_mask": mask})[0]
    e = np.exp(logits - logits.max(axis=1, keepdims=True))
    return (e / e.sum(axis=1, keepdims=True))[:, 1]


def main():
    test = load_dataset("SetFit/enron_spam")["test"]
    texts, labels = test["text"][:N_ACC], np.array(test["label"][:N_ACC])

    for name in ("model_fp32.onnx", "model_int8.onnx"):
        tier2.TIER2_MODEL = name
        t2 = tier2.Tier2()

        probs = np.array([t2(t) for t in texts])
        acc = np.mean((probs >= 0.5) == labels)

        for t in texts[:3]:
            t2(t)  # warm-up
        t0 = time.perf_counter()
        for t in texts[:N_LAT]:
            t2(t)
        single_ms = (time.perf_counter() - t0) * 1000 / N_LAT

        t0 = time.perf_counter()
        for i in range(0, 96, 8):
            batch_probs(t2, texts[i:i + 8])
        batch_ms = (time.perf_counter() - t0) * 1000 / 96

        print(f"\n[{name}] accuracy on {N_ACC} test emails: {acc:.1%}")
        print(f"[{name}] latency one-at-a-time: {single_ms:.1f} ms/email "
              f"(~{1000 / single_ms:.0f} emails/s per core)")
        print(f"[{name}] latency batch of 8:    {batch_ms:.1f} ms/email")

    tier2.TIER2_MODEL = "model_int8.onnx"
    t2 = tier2.Tier2()
    for subj, body in [("Password reset", "Your verification code is 4821"),
                       ("Win a free prize urgent!", "Click link immediately to claim cash reward")]:
        print(f"\nTier 2 spam score for '{subj}': {t2(subj + ' ' + body):.3f}")


if __name__ == "__main__":
    main()
