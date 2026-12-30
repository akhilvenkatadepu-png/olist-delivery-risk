"""Read aggregate evidence from the local Stage 9 HTTP server."""
import json
import os
from http.client import HTTPConnection
from urllib.parse import urlencode

PORT = int(os.environ.get("OLIST_API_PORT", "8059"))
BASE = f"http://127.0.0.1:{PORT}"
MODEL = "34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee"


def get(path, **query):
    suffix = "?" + urlencode(query) if query else ""
    conn = HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        conn.request("GET", path + suffix, headers={"Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200 or "application/json" not in response.getheader("Content-Type", ""):
            raise ValueError(f"{path} did not return evidence (HTTP {response.status}).")
        return json.loads(response.read())
    finally:
        conn.close()


def verify_service():
    health = get("/health")
    if health.get("status") != "ok" or health.get("verified_reports") != 4:
        raise ValueError("The server did not confirm all four source reports.")
    decision = get("/api/v1/decision")
    if (decision.get("model_sha256") != MODEL or decision.get("operational_use") is not False
            or decision.get("v1") != "rejected" or decision.get("v2") != "research_only"):
        raise ValueError("Unexpected model or decision. Check the Stage 9 server and port.")
    return decision
