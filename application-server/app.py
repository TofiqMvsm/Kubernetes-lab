import os
import socket
import time
from datetime import date, datetime, timedelta

import requests
from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

app = Flask(__name__)
HISTORY_SERVER_URI = os.environ.get("HISTORY_SERVER_URI", "http://history-server:80")

# Prometheus metrics
VERSION = os.environ.get("APP_VERSION", "unknown")
CONTAINER = os.environ.get("POD_NAME", socket.gethostname())

START_TIME = Gauge(
    "application_server_start_time",
    "Unix timestamp of when the application started",
    ["version", "container"],
)
START_TIME.labels(version=VERSION, container=CONTAINER).set(int(time.time()))

REQUESTS = Counter(
    "application_server_requests",  # exposed as application_server_requests_total
    "Count of requests to the Application Server",
    ["version", "container", "status_code"],
)


@app.after_request
def count_request(response):
    REQUESTS.labels(version=VERSION, container=CONTAINER,
                    status_code=str(response.status_code)).inc()
    return response


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), content_type="text/plain; charset=utf-8")


@app.route("/api/health")
def health():
    return jsonify({"message": "Application server is working properly"}), 200


@app.route("/api/optimal-prices", strict_slashes=False)
def optimal_prices():
    day = request.args.get("day")
    length = request.args.get("length", type=int)
    if not day or length is None or not 1 <= length <= 24:
        return jsonify({"error": "Use ?length=<1-24>&day=YYYY-MM-DD"}), 400
    try:
        date.fromisoformat(day)
    except ValueError:
        return jsonify({"error": "day must be in YYYY-MM-DD format"}), 400

    try:
        resp = requests.get(f"{HISTORY_SERVER_URI}/api/prices", params={"day": day}, timeout=10)
    except requests.RequestException as exc:
        return jsonify({"error": f"History server unreachable: {exc}"}), 502
    if resp.status_code != 200:
        return jsonify({"error": f"No price data found for {day}"}), 404

    rows = resp.json()
    if not isinstance(rows, list):
        return jsonify({"error": f"No price data found for {day}"}), 404
    same_day = [r for r in rows if str(r["estonian_time"]).startswith(day)]
    rows = sorted(same_day or rows, key=lambda r: r["timestamp"])
    if not rows:
        return jsonify({"error": f"No price data found for {day}"}), 404

    step = int(rows[1]["timestamp"]) - int(rows[0]["timestamp"]) if len(rows) > 1 else 3600
    if step <= 0 or 3600 % step != 0:
        step = 3600
    window = length * (3600 // step)
    if window > len(rows):
        return jsonify({"error": f"Not enough price data for a {length} hour period"}), 400

    prices = [float(r["price"]) for r in rows]
    best_i, best_sum = 0, None
    for i in range(len(prices) - window + 1):
        s = sum(prices[i:i + window])
        if best_sum is None or s < best_sum:
            best_i, best_sum = i, s

    total = round(best_sum * step / 3600, 2)
    start = datetime.fromisoformat(rows[best_i]["estonian_time"])
    end = start + timedelta(hours=length)
    return jsonify({
        "start-time": start.isoformat(),
        "end-time": end.isoformat(),
        "total-price": total,
    }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
