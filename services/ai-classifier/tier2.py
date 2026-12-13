"""
Tier 2 runtime: DistilBERT spam model in ONNX format.
Needs only onnxruntime + tokenizers (no PyTorch, no transformers).
"""
import os

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

TIER2_DIR = os.getenv("TIER2_DIR", "models/tier2")
TIER2_MODEL = os.getenv("TIER2_MODEL", "model_int8.onnx")
TIER2_THREADS = int(os.getenv("TIER2_THREADS", "1"))  # cores per inference
MAX_LEN = 256


class Tier2:
    def __init__(self):
        self.tok = Tokenizer.from_file(os.path.join(TIER2_DIR, "tokenizer.json"))
        self.tok.enable_truncation(max_length=MAX_LEN)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = TIER2_THREADS
        self.sess = ort.InferenceSession(os.path.join(TIER2_DIR, TIER2_MODEL), opts,
                                         providers=["CPUExecutionProvider"])

    def __call__(self, text):
        enc = self.tok.encode(text)
        ids = np.array([enc.ids], dtype=np.int64)
        mask = np.array([enc.attention_mask], dtype=np.int64)
        logits = self.sess.run(None, {"input_ids": ids, "attention_mask": mask})[0][0]
        e = np.exp(logits - logits.max())
        return float(e[1] / e.sum())  # probability of spam (label 1)


def load():
    """Return a Tier2 scorer, or None if the model files aren't there."""
    path = os.path.join(TIER2_DIR, TIER2_MODEL)
    if not os.path.exists(path):
        print(f"INFO: {path} not found, Tier 2 disabled")
        return None
    return Tier2()
