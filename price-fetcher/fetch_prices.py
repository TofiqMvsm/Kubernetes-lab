import os
import sys
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

TALLINN = ZoneInfo("Europe/Tallinn")

# Tomorrow 00:00 -> day after 00:00 in Estonian time (handles summer/winter time)
tomorrow = (datetime.now(TALLINN) + timedelta(days=1)).date()
start_local = datetime.combine(tomorrow, time(0, 0), tzinfo=TALLINN)
end_local = datetime.combine(tomorrow + timedelta(days=1), time(0, 0), tzinfo=TALLINN)

start_param = start_local.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
end_param = end_local.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
print("Start:", start_param)
print("End:  ", end_param)

response = requests.get(
    "https://dashboard.elering.ee/api/nps/price",
    params={"start": start_param, "end": end_param},
    timeout=30,
)
response.raise_for_status()
data = response.json()

prices_data = []
for entry in data.get("data", {}).get("ee", []):
    ts = int(entry["timestamp"])
    if ts >= int(end_local.timestamp()):
        continue  # Elering includes the end boundary; keep only tomorrow
    prices_data.append({
        "estonian_time": datetime.fromtimestamp(ts, tz=TALLINN).isoformat(),
        "price": entry["price"],
        "timestamp": ts,
    })

if not prices_data:
    print("No prices returned by Elering yet")
    sys.exit(1)

day_str = tomorrow.strftime('%Y-%m-%d')
history_server_uri = os.environ.get("HISTORY_SERVER_URI", "http://history-server.production.svc.cluster.local:80")
target_url = f"{history_server_uri}/api/prices?day={day_str}"
print(f"Sending {len(prices_data)} records to {target_url}...")

post_response = requests.post(target_url, json=prices_data, timeout=30)
print("Response status:", post_response.status_code)
print("Response body:", post_response.text)
if post_response.status_code >= 300:
    sys.exit(1)
