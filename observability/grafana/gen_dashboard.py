"""Writes observability/grafana/dashboards/mail-router.json. Run from repo root."""
import json, os
os.makedirs("observability/grafana/dashboards", exist_ok=True)
DS = {"type": "prometheus", "uid": "prometheus"}
R = "$__rate_interval"
panels, y = [], 0

def row(title):
    global y
    panels.append({"type": "row", "title": title, "collapsed": False,
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": y}, "id": len(panels) + 1, "panels": []})
    y += 1

def ts(title, targets, x, w=12, h=8, unit="short", desc="", threshold=None):
    fc = {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 10}}, "overrides": []}
    if threshold is not None:
        fc["defaults"]["thresholds"] = {"mode": "absolute", "steps": [
            {"color": "green", "value": None}, {"color": "red", "value": threshold}]}
        fc["defaults"]["custom"]["thresholdsStyle"] = {"mode": "line"}
    panels.append({"type": "timeseries", "title": title, "description": desc, "datasource": DS,
                   "gridPos": {"h": h, "w": w, "x": x, "y": y}, "id": len(panels) + 1,
                   "fieldConfig": fc,
                   "options": {"legend": {"displayMode": "list", "placement": "bottom"},
                               "tooltip": {"mode": "multi"}},
                   "targets": [{"datasource": DS, "expr": e, "legendFormat": l, "refId": chr(65 + i)}
                               for i, (e, l) in enumerate(targets)]})

def stat(title, expr, x, w=6, unit="short", desc=""):
    panels.append({"type": "stat", "title": title, "description": desc, "datasource": DS,
                   "gridPos": {"h": 4, "w": w, "x": x, "y": y}, "id": len(panels) + 1,
                   "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
                   "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value"},
                   "targets": [{"datasource": DS, "expr": expr, "refId": "A", "instant": True}]})

def quantiles(metric):
    return [(f"histogram_quantile({q}, sum by (le) (rate({metric}_bucket[{R}])))", f"p{int(q*100)}")
            for q in (0.5, 0.95, 0.99)]

# headline numbers
stat("Emails accepted (range)", "sum(increase(edge_ingestion_requests_total[$__range]))", 0)
stat("Emails processed by workers (range)", "sum(increase(worker_messages_processed_total[$__range]))", 6)
stat("Tier 2 share (range)", 'sum(increase(classifier_requests_total{tier="2"}[$__range])) / sum(increase(classifier_requests_total[$__range]))', 12,
     unit="percentunit", desc="Fraction of emails Tier 1 was unsure about and sent to DistilBERT")
stat("AI fallbacks to 'unscored' (range)", "sum(increase(worker_ai_fallback_total[$__range]))", 18,
     desc="Classifier calls that timed out (>200 ms) or were short-circuited by the breaker")
y += 4

row("Edge ingestion")
ts("Edge requests / s", [(f"sum without (instance, job) (rate(edge_ingestion_requests_total[{R}]))", "")], 0, unit="reqps")
ts("Edge accept latency", quantiles("edge_ingestion_duration_seconds"), 12, unit="s")
y += 8

row("Delivery workers")
ts("Worker messages / s (by outcome)", [(f"sum without (instance, job) (rate(worker_messages_processed_total[{R}]))", "")], 0, unit="ops")
ts("Worker delivery latency", quantiles("worker_delivery_duration_seconds"), 12, unit="s")
y += 8

row("AI classifier")
ts("Classifications / s by tier", [(f"sum by (tier) (rate(classifier_requests_total[{R}]))", "tier {{tier}}")], 0, unit="reqps")
ts("Classifier inference time by tier (p50 / p95)",
   [(f"histogram_quantile({q}, sum by (le, tier) (rate(classifier_inference_seconds_bucket[{R}])))",
     f"p{int(q*100)} tier {{{{tier}}}}") for q in (0.5, 0.95)], 12, unit="s")
y += 8
ts("Worker -> classifier call latency (200 ms timeout line)", quantiles("worker_ai_inference_duration_seconds"), 0,
   unit="s", threshold=0.2, desc="Measured by the worker; calls above the red line time out and fall back to 'unscored'")
ts("AI fallbacks / s by reason", [(f"sum by (reason) (rate(worker_ai_fallback_total[{R}]))", "{{reason}}")], 12, unit="ops")
y += 8
ts("Classifier verdicts / s (label, priority)",
   [(f"sum by (label, priority) (rate(classifier_requests_total[{R}]))", "{{label}} / {{priority}}")], 0, w=24, unit="reqps")

dash = {"uid": "mail-router", "title": "Mail Router - Pipeline & AI Classifier", "schemaVersion": 39,
        "time": {"from": "now-15m", "to": "now"}, "refresh": "5s", "tags": ["cs6650"],
        "timezone": "browser", "editable": True, "panels": panels}
with open("observability/grafana/dashboards/mail-router.json", "w") as f:
    json.dump(dash, f, indent=2)
print(f"wrote dashboard with {len(panels)} panels")
