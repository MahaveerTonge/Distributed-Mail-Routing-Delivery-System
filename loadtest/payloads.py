"""
Fake but realistic email generator for load tests.

Sizes matter: Tier 2 cost grows with email length, so every test sends
a mix of sizes instead of one short test email.
"""
import os
import random
import uuid

SPAM_PHRASES = [
    "win a free prize", "claim your cash reward", "limited time offer",
    "click the link below", "you have been selected", "verify your bank account",
    "cheap meds online", "act now before it expires", "congratulations winner",
]
HAM_PHRASES = [
    "please find the notes attached", "can we move the meeting to thursday",
    "here is the quarterly update", "let me know your thoughts on the draft",
    "the deployment finished without errors", "thanks for the quick review",
    "your order confirmation is below", "the invoice for november is attached",
]
FILLER = ("the team reviewed the plan and agreed to follow up next week with "
          "updated numbers and a short summary for everyone involved").split()

# words per size class (roughly 1.3 tokens per word)
SIZES = {
    "small": 40,       # short notification
    "medium": 250,     # normal email, near the 256-token cap
    "large": 1500,     # long email, always truncated by Tier 2
    "huge": 170_000,   # ~1 MB, worst-case payload
}


def _size_mix():
    """SIZE_MIX like 'small:60,medium:30,large:10' -> (names, weights)."""
    raw = os.getenv("SIZE_MIX", "small:60,medium:30,large:10")
    pairs = [p.split(":") for p in raw.split(",") if p]
    return [n for n, _ in pairs], [float(w) for _, w in pairs]


SIZE_NAMES, SIZE_WEIGHTS = _size_mix()
SPAM_RATE = float(os.getenv("SPAM_RATE", "0.3"))

_huge_cache = {}


def _body(words, spammy):
    if words in _huge_cache:  # 1 MB bodies: build once, reuse
        return _huge_cache[words]
    phrases = SPAM_PHRASES if spammy else HAM_PHRASES
    out = []
    while len(out) < words:
        out.extend(random.choice(phrases).split())
        out.extend(random.sample(FILLER, 6))
    text = " ".join(out[:words])
    if words >= 100_000:
        _huge_cache[words] = text
    return text


def make_email():
    size = random.choices(SIZE_NAMES, SIZE_WEIGHTS)[0]
    spammy = random.random() < SPAM_RATE
    n = random.randint(1, 5000)
    return size, {
        "from": f"sender{n}@example.com",
        "to": f"user{random.randint(1, 5000)}@example.org",
        "subject": (random.choice(SPAM_PHRASES) if spammy else random.choice(HAM_PHRASES)).title()
                   + f" #{uuid.uuid4().hex[:6]}",
        "body": _body(SIZES[size], spammy),
    }
