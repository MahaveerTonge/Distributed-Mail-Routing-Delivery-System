"""
Tier 2: download a pretrained DistilBERT spam model, export it to ONNX,
shrink it to int8, then check accuracy and speed on real Enron emails.

Model: tony4194/distilbert-spamEmail (DistilBERT fine-tuned on Enron-Spam,
label 0 = ham, 1 = spam). No training on our side.

Output (everything the service needs, no PyTorch at runtime):
  models/tier2/model_int8.onnx   <- used by the service
  models/tier2/model_fp32.onnx   <- full-size version, for comparison only
  models/tier2/tokenizer.json

Run:  python export_tier2.py
"""
import os
import time

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_ID = "Ilyankhan69/email-spam-filter"
OUT_DIR = "models/tier2"
MAX_LEN = 256  # cut long emails to 256 tokens: keeps latency bounded
FP32_PATH = f"{OUT_DIR}/model_fp32.onnx"
INT8_PATH = f"{OUT_DIR}/model_int8.onnx"


def export():
    os.makedirs(OUT_DIR, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_ID, use_safetensors=True).eval()  # avoids torch.load
    print("Labels:", model.config.id2label)  # expect 0 = ham, 1 = spam

    tok.save_pretrained(OUT_DIR)  # writes tokenizer.json (used at runtime)

    dummy = tok(["hello world"], return_tensors="pt")
    kwargs = dict(
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={"input_ids": {0: "batch", 1: "seq"},
                      "attention_mask": {0: "batch", 1: "seq"},
                      "logits": {0: "batch"}},
        opset_version=17,
    )
    args = (dummy["input_ids"], dummy["attention_mask"])
    try:
        torch.onnx.export(model, args, FP32_PATH, dynamo=False, **kwargs)
    except TypeError:  # older torch has no "dynamo" argument
        torch.onnx.export(model, args, FP32_PATH, **kwargs)

    # int8 weights: ~4x smaller file, usually faster on CPU
    quantize_dynamic(FP32_PATH, INT8_PATH, weight_type=QuantType.QInt8)

    for p in (FP32_PATH, INT8_PATH):
        print(f"{p}: {os.path.getsize(p) / 1e6:.0f} MB")
    return tok


def spam_prob(session, tok, texts):
    enc = tok(texts, truncation=True, max_length=MAX_LEN,
              padding=True, return_tensors="np")
    logits = session.run(None, {"input_ids": enc["input_ids"].astype(np.int64),
                                "attention_mask": enc["attention_mask"].astype(np.int64)})[0]
    e = np.exp(logits - logits.max(axis=1, keepdims=True))
    return (e / e.sum(axis=1, keepdims=True))[:, 1]


def evaluate(tok):
    from datasets import load_dataset
    test = load_dataset("SetFit/enron_spam")["test"]
    texts, labels = test["text"][:300], np.array(test["label"][:300])

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1  # one core per request: honest CPU numbers

    for name, path in (("fp32", FP32_PATH), ("int8", INT8_PATH)):
        sess = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])

        probs = np.concatenate([spam_prob(sess, tok, texts[i:i + 16])
                                for i in range(0, len(texts), 16)])
        acc = np.mean((probs >= 0.5) == labels)

        spam_prob(sess, tok, texts[:3])  # warm-up
        t0 = time.perf_counter()
        for t in texts[:100]:
            spam_prob(sess, tok, [t])
        single_ms = (time.perf_counter() - t0) * 1000 / 100

        t0 = time.perf_counter()
        for i in range(0, 96, 8):
            spam_prob(sess, tok, texts[i:i + 8])
        batch_ms = (time.perf_counter() - t0) * 1000 / 96

        print(f"\n[{name}] accuracy on 300 test emails: {acc:.1%}")
        print(f"[{name}] latency one-at-a-time: {single_ms:.1f} ms/email "
              f"(~{1000 / single_ms:.0f} emails/s per core)")
        print(f"[{name}] latency batch of 8:    {batch_ms:.1f} ms/email")

    sess = ort.InferenceSession(INT8_PATH, opts, providers=["CPUExecutionProvider"])
    p = spam_prob(sess, tok, ["Password reset Your verification code is 4821"])[0]
    print(f"\nPassword-reset example, Tier 2 spam score: {p:.3f}")


if __name__ == "__main__":
    tok = export()
    evaluate(tok)
