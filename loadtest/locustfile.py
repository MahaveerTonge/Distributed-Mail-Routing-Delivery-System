"""
Load tests for the Distributed Mail Routing system.

Pick WHO is tested with the user class, and HOW with SHAPE:

  MailUser        -> POST /v1/messages on edge-ingestion (whole pipeline)
  ClassifierUser  -> POST /classify on ai-classifier directly (Exp 4)

  SHAPE=steady    constant RPS                         (base case)
  SHAPE=ramp      RPS goes up in steps                 (Exp 1 scaling)
  SHAPE=spike     low -> sudden burst -> low again     (Exp 2 queue absorbs/drains)
  SHAPE=worst     spike with big emails                (pathological case)

Each simulated user sends 1 request/second, so users == target RPS.

Example:
  SHAPE=steady RPS=200 locust -f locustfile.py MailUser --headless \
      --csv results/steady --processes -1
"""
import csv
import os
import time

from locust import FastHttpUser, LoadTestShape, constant_throughput, events, task

from payloads import make_email

EDGE_URL = os.getenv("EDGE_URL", "http://localhost:8080")
CLASSIFIER_URL = os.getenv("CLASSIFIER_URL", "http://localhost:8001")
RESULTS_DIR = os.getenv("RESULTS_DIR", "results")
LOOKUP_EVERY = int(os.getenv("LOOKUP_EVERY", "20"))  # status lookup every Nth send

os.makedirs(RESULTS_DIR, exist_ok=True)

# ---------- manifest of accepted message IDs (for the lost-message audit) ----------
_manifest = None


def _record(message_id, size):
    global _manifest
    if _manifest is None:
        f = open(os.path.join(RESULTS_DIR, f"sent_{os.getpid()}.csv"), "a", newline="")
        _manifest = (f, csv.writer(f))
    _manifest[1].writerow([message_id, size, time.time()])


@events.quitting.add_listener
def _close_manifest(**_):
    if _manifest:
        _manifest[0].close()


def _check(resp, name):
    """202/200 = accepted, 503 = load shed (counted separately), else failure."""
    if resp.status_code in (200, 202):
        resp.success()
        return True
    if resp.status_code == 503:
        resp.failure("503 load shed")
    else:
        resp.failure(f"HTTP {resp.status_code}")
    return False


# ---------- users ----------
class MailUser(FastHttpUser):
    host = EDGE_URL
    wait_time = constant_throughput(1)

    def on_start(self):
        self.sent = 0

    @task
    def send(self):
        size, email = make_email()
        with self.client.post("/v1/messages", json=email,
                              name=f"POST /v1/messages [{size}]",
                              catch_response=True) as resp:
            if not _check(resp, size):
                return
            try:
                mid = resp.json().get("message_id")
            except Exception:
                mid = None
            if mid:
                _record(mid, size)
                self.sent += 1
                if self.sent % LOOKUP_EVERY == 0:
                    self.client.get(f"/v1/messages/{mid}", name="GET /v1/messages/[id]")


class ClassifierUser(FastHttpUser):
    host = CLASSIFIER_URL
    wait_time = constant_throughput(1)

    @task
    def classify(self):
        size, email = make_email()
        with self.client.post("/classify",
                              json={"subject": email["subject"], "body": email["body"]},
                              name=f"POST /classify [{size}]",
                              catch_response=True) as resp:
            _check(resp, size)  # Tier 1 vs Tier 2 split is in the classifier's /metrics


# ---------- load shapes ----------
def _i(name, default):
    return int(os.getenv(name, default))


class EnvShape(LoadTestShape):
    """Stages as (end_time_s, users). users == requests/second."""

    def __init__(self):
        super().__init__()
        shape = os.getenv("SHAPE", "steady")
        rps, dur = _i("RPS", 200), _i("DURATION", 180)

        if shape == "steady":
            self.stages = [(dur, rps)]
        elif shape == "ramp":
            step, steps = _i("STEP_SECONDS", 60), [100, 250, 500, 1000, 2000, 3500, 5000]
            top = _i("MAX_RPS", 1000)
            self.stages = [((i + 1) * step, s) for i, s in enumerate(x for x in steps if x <= top)]
        elif shape in ("spike", "worst"):
            base, peak = _i("BASE_RPS", 100), _i("PEAK_RPS", 1000)
            self.stages = [(60, base), (60 + _i("SPIKE_SECONDS", 30), peak), (240, base)]
        else:
            raise ValueError(f"unknown SHAPE={shape}")
        print(f"[shape={shape}] stages (end_s, rps): {self.stages}")

    def tick(self):
        t = self.get_run_time()
        for end, users in self.stages:
            if t < end:
                return users, max(users, 50)  # (users, spawn rate per second)
        return None  # stop
