"""Bounded, read-only smoke test of the public Render deployment (no secrets)."""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
import uuid

BASE = "https://bicopilot.onrender.com"
CASES = [
    (
        "total revenue 2017",
        "SELECT SUM(oi.price) AS revenue FROM fact_order_items oi "
        "JOIN dim_date d ON oi.purchase_date = d.date_key "
        "WHERE oi.status = 'delivered' AND d.year = 2017",
    ),
    (
        "What was the average order value for delivered orders in 2018?",
        "SELECT AVG(o.product_value) AS avg_order_value FROM fact_orders o "
        "JOIN dim_date d ON o.purchase_date = d.date_key "
        "WHERE o.status = 'delivered' AND d.year = 2018",
    ),
]


def request(path, body=None, timeout=100):
    req = urllib.request.Request(
        BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "BI-Copilot-live-smoke/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def main():
    deadline = time.monotonic() + 150
    while True:
        try:
            health = request("/healthz", timeout=15)
            if health.get("ok"):
                break
        except (OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError("Live health check timed out")
        time.sleep(5)
    assert "tracing" in health, "Old API version: tracing field missing"
    print("Live health:", json.dumps(health), flush=True)
    assert health["llm"] not in ("fake", ""), "Live app is using deterministic model, not a real LLM"
    fresh = 0
    for question, gold_sql in CASES:
        gold = request("/sql", {"sql": gold_sql, "role": "analyst"})
        start = time.monotonic()
        answer = request(
            "/chat",
            {"question": question, "role": "analyst", "retain_memory": False, "session_id": str(uuid.uuid4())},
        )
        elapsed = time.monotonic() - start
        assert answer.get("status") == "answered", f"{question}: {answer.get('status')}"
        assert not answer.get("fallback_error"), f"{question}: model fallback"
        assert answer.get("llm") not in ("fake", "", None), f"{question}: deterministic model"
        assert answer.get("answer"), f"{question}: no answer text"
        expected = float(gold["rows"][0][0])
        actual = float(answer["rows"][0][0])
        assert math.isclose(actual, expected, rel_tol=1e-5, abs_tol=0.02), (
            f"{question}: expected {expected}, got {actual}"
        )
        fresh += not answer.get("cached", False)
        print(
            json.dumps(
                {
                    "question": question,
                    "result": actual,
                    "reference": expected,
                    "llm": answer["llm"],
                    "cached": answer.get("cached", False),
                    "latency_s": round(elapsed, 2),
                    "status": "PASS",
                }
            ),
            flush=True,
        )
    assert fresh, "Both queries were cached; no fresh model execution verified"
    print(f"PASS: {len(CASES)} matching reference results; {fresh} fresh non-fallback queries.", flush=True)


if __name__ == "__main__":
    main()
