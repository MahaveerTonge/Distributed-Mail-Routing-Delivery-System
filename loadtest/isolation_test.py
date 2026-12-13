"""
Destination-isolation experiment: does one bad mail domain hurt healthy ones?

Sends N emails to healthy.test and N to slow.test (interleaved), makes slow.test
bad through mock-smtp, then polls every message until it is DELIVERED or BOUNCED.

  --mode slow     slow.test answers after --delay-ms (default 3000 ms).
                  Question: how long do healthy.test emails wait?
  --mode outage   slow.test fails every delivery for --outage-sec (default 30 s),
                  then recovers. Question: how many slow.test emails bounce?

Run once with the worker's isolation off and once with it on (PowerShell):

  $env:DELIVERY_MODE="http"; $env:DEST_ISOLATION="off"; docker compose up -d delivery-worker
  python loadtest/isolation_test.py --mode slow --label off
  $env:DEST_ISOLATION="on"; docker compose up -d delivery-worker
  python loadtest/isolation_test.py --mode slow --label on

Only the Python standard library is needed.
"""
import argparse
import json
import os
import statistics
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

EDGE_URL = os.getenv("EDGE_URL", "http://localhost:8080")
MOCK_URL = os.getenv("MOCK_URL", "http://localhost:8082")
RESULTS_DIR = os.getenv("RESULTS_DIR", "results")
HEALTHY, SLOW = "healthy.test", "slow.test"
TERMINAL = {"DELIVERED", "BOUNCED"}


def http(method, url, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def mock_config(**params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return http("POST", f"{MOCK_URL}/config?{query}")


def send(domain, i):
    body = {
        "from": "loadtest@sender.test",
        "to": f"user{i}@{domain}",
        "subject": f"isolation test {i}",
        "body": f"Destination isolation experiment message {i} {uuid.uuid4()}",
    }
    t0 = time.time()
    r = http("POST", f"{EDGE_URL}/v1/messages", body)
    return {"id": r["message_id"], "domain": domain, "sent": t0, "done": None, "status": "ACCEPTED"}


def status(mid):
    try:
        return str(http("GET", f"{EDGE_URL}/v1/messages/{mid}", timeout=5).get("status", "?"))
    except Exception:
        return "?"


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return s[k]


def summarize(msgs, domain):
    mine = [m for m in msgs if m["domain"] == domain]
    lat = [m["done"] - m["sent"] for m in mine if m["status"] == "DELIVERED"]
    return {
        "sent": len(mine),
        "delivered": sum(m["status"] == "DELIVERED" for m in mine),
        "bounced": sum(m["status"] == "BOUNCED" for m in mine),
        "unfinished": sum(m["status"] not in TERMINAL for m in mine),
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": round(pct(lat, 95), 2) if lat else None,
        "max_s": round(max(lat), 2) if lat else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["slow", "outage"], default="slow")
    ap.add_argument("--label", default="run", help="e.g. off / on (the worker's DEST_ISOLATION)")
    ap.add_argument("-n", type=int, default=40, help="emails per domain")
    ap.add_argument("--delay-ms", type=int, default=3000)
    ap.add_argument("--outage-sec", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=180)
    a = ap.parse_args()

    http("POST", f"{MOCK_URL}/reset")
    if a.mode == "slow":
        mock_config(slow_domain=SLOW, slow_delay_ms=a.delay_ms, slow_fail_rate=0)
    else:
        mock_config(slow_domain=SLOW, slow_delay_ms=0, slow_fail_rate=100)
    print(f"mode={a.mode} label={a.label}: sending {a.n} emails to {HEALTHY} and {a.n} to {SLOW}")

    order = [(d, i) for i in range(a.n) for d in (SLOW, HEALTHY)]
    with ThreadPoolExecutor(16) as pool:
        msgs = list(pool.map(lambda x: send(*x), order))
    start = min(m["sent"] for m in msgs)

    recovered = threading.Event()
    if a.mode == "outage":
        def recover():
            time.sleep(a.outage_sec)
            mock_config(slow_domain=SLOW, slow_delay_ms=0, slow_fail_rate=0)
            recovered.set()
            print(f"  {SLOW} recovered after {a.outage_sec}s")
        threading.Thread(target=recover, daemon=True).start()

    deadline = start + a.timeout + (a.outage_sec if a.mode == "outage" else 0)
    with ThreadPoolExecutor(16) as pool:
        while time.time() < deadline:
            pending = [m for m in msgs if m["status"] not in TERMINAL]
            if not pending:
                break
            for m, st in zip(pending, pool.map(lambda m: status(m["id"]), pending)):
                if st in TERMINAL and m["status"] not in TERMINAL:
                    m["done"] = time.time()
                m["status"] = st
            h = summarize(msgs, HEALTHY)
            s = summarize(msgs, SLOW)
            print(f"  t={time.time() - start:5.1f}s  healthy {h['delivered']}/{h['sent']} delivered"
                  f"  |  slow {s['delivered']} delivered, {s['bounced']} bounced", end="\r")
            time.sleep(0.5)
    print()

    stats = http("GET", f"{MOCK_URL}/stats")
    mock_config(slow_domain="", slow_delay_ms=0, slow_fail_rate=0)
    result = {
        "mode": a.mode, "label": a.label, "n_per_domain": a.n,
        "delay_ms": a.delay_ms if a.mode == "slow" else None,
        "outage_sec": a.outage_sec if a.mode == "outage" else None,
        "healthy": summarize(msgs, HEALTHY), "slow": summarize(msgs, SLOW),
        "mock_duplicates": stats.get("duplicates"),
        "mock_failed_attempts": stats.get("failed_attempts"),
    }
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, f"isolation_{a.mode}_{a.label}.json")
    with open(path, "w") as f:
        json.dump(result, f, indent=2)

    print(f"\n=== {a.mode} / {a.label} ===")
    for d in ("healthy", "slow"):
        r = result[d]
        print(f"{d:8s} delivered {r['delivered']}/{r['sent']}  bounced {r['bounced']}  "
              f"unfinished {r['unfinished']}  p50 {r['p50_s']}s  p95 {r['p95_s']}s  max {r['max_s']}s")
    print(f"mock-smtp duplicates {result['mock_duplicates']}, failed attempts {result['mock_failed_attempts']}")
    print(f"saved {path}")


if __name__ == "__main__":
    main()
