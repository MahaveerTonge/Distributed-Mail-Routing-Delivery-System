"""
After a test: look up every accepted message and count final states.
Answers "did we lose any email?" (target: 0 lost).

Run:  python audit.py            (reads results/sent_*.csv)
      SAMPLE=2000 python audit.py   (check a random sample only)
"""
import collections
import csv
import glob
import json
import os
import random
import urllib.request

EDGE_URL = os.getenv("EDGE_URL", "http://localhost:8080")
RESULTS_DIR = os.getenv("RESULTS_DIR", "results")
SAMPLE = int(os.getenv("SAMPLE", "0"))


def lookup(mid):
    try:
        with urllib.request.urlopen(f"{EDGE_URL}/v1/messages/{mid}", timeout=5) as r:
            data = json.loads(r.read())
            return str(data.get("status") or data.get("state") or "unknown_format")
    except urllib.error.HTTPError as e:
        return "NOT_FOUND" if e.code == 404 else f"http_{e.code}"
    except Exception:
        return "lookup_error"


def main():
    ids = []
    for path in glob.glob(os.path.join(RESULTS_DIR, "sent_*.csv")):
        with open(path) as f:
            ids += [row[0] for row in csv.reader(f) if row]
    unique = set(ids)
    print(f"Accepted (manifest): {len(ids):,}  unique IDs: {len(unique):,}  "
          f"duplicate IDs issued: {len(ids) - len(unique)}")

    check = list(unique)
    if SAMPLE and SAMPLE < len(check):
        check = random.sample(check, SAMPLE)
        print(f"Checking a random sample of {SAMPLE:,}")

    counts = collections.Counter(lookup(m) for m in check)
    for state, n in counts.most_common():
        print(f"  {state:<16} {n:>8,}  ({n / len(check):.2%})")
    lost = counts.get("NOT_FOUND", 0)
    print(f"\nLOST (accepted but not found): {lost}")


if __name__ == "__main__":
    main()
