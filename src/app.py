import hmac
import json
import math
import os
import socket
from urllib.parse import urlencode
from urllib.request import urlopen

from flask import Flask, render_template, request

app = Flask(__name__)
PROBE_QUERY = '{__name__=~"up|probe_success|probe_duration_seconds|lab:probe_uptime24h:ratio",job="lab-endpoints"}'


def probe_results(prometheus_url):
    url = f"{prometheus_url.rstrip('/')}/api/v1/query?{urlencode({'query': PROBE_QUERY})}"
    with urlopen(url, timeout=3) as response:
        payload = json.load(response)
    if payload["status"] != "success":
        raise ValueError("Prometheus query failed")

    targets = {}
    for sample in payload["data"]["result"]:
        labels = sample["metric"]
        value = float(sample["value"][1])
        if math.isfinite(value):
            targets.setdefault(labels["instance"], {})[labels["__name__"]] = value

    rows = []
    for target, metrics in sorted(targets.items()):
        current = metrics.get("probe_success") if metrics.get("up") == 1 else None
        status = {0: "Down", 1: "Up"}.get(current, "Unknown")
        duration = metrics.get("probe_duration_seconds") if current is not None else None
        uptime = metrics.get("lab:probe_uptime24h:ratio")
        rows.append({
            "target": target,
            "status": status,
            "latency": f"{duration * 1000:.0f} ms" if duration is not None else "–",
            "uptime": f"{uptime:.1%}" if uptime is not None else "–",
        })
    return rows


@app.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/healthz")
def health():
    return "ok\n"


@app.get("/")
def status():
    username = os.environ.get("STATUS_USER", "")
    password = os.environ.get("STATUS_PASSWORD", "")
    if username or password or os.environ.get("STATUS_AUTH_REQUIRED") == "true":
        auth = request.authorization
        if not (
            username and password and auth and auth.type == "basic"
            and hmac.compare_digest((auth.username or "").encode(), username.encode())
            and hmac.compare_digest((auth.password or "").encode(), password.encode())
        ):
            return "Sign in to view service status.\n", 401, {
                "WWW-Authenticate": 'Basic realm="GitOps Cluster Lab", charset="UTF-8"',
            }

    prometheus_url = os.environ.get("PROMETHEUS_URL")
    rows = []
    message = "Prometheus is not configured for this instance."
    code = 200
    if prometheus_url:
        try:
            rows = probe_results(prometheus_url)
            message = "Waiting for the first probe samples."
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            message = "Prometheus is temporarily unavailable."
            code = 503
    return render_template("status.html", rows=rows, message=message, host=socket.gethostname()), code


if __name__ == "__main__":
    app.run(port=8080)
