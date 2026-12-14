"""Bounded, read-only smoke test of the public Render deployment (no secrets).

Two things are checked, in this order:

1. The revision. With --expect-commit the script waits until /healthz reports that commit (or a later one that
   contains it), so a result is never credited to the build that was live before the deploy finished.
2. The model path. Two questions are asked of the live site and their figures compared with reference SQL run
   through the site's own console. Skipped with --revision-only, which makes the check free: no model call.

    python scripts/check_live_queries.py                                  # the model path, whatever is live
    python scripts/check_live_queries.py --expect-commit <sha>            # wait for <sha>, then the model path
    python scripts/check_live_queries.py --expect-commit <sha> --revision-only
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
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


def notice(title: str, message: str) -> None:
    """A line in the log and, on GitHub Actions, an annotation on the run."""
    print(f"::notice title={title}::{message}", flush=True)


def same_commit(expected: str, live: str | None) -> bool:
    """A short hash matches the full one it abbreviates; seven characters is the least that counts."""
    if not live or min(len(expected), len(live)) < 7:
        return False
    return expected.startswith(live) or live.startswith(expected)


def contains(expected: str, live: str) -> bool:
    """True when `live` is a later commit that already includes `expected`: a newer push was deployed
    while this check waited. Needs the repository's history; without it the answer is no."""
    try:
        for attempt in range(2):
            known = subprocess.run(["git", "cat-file", "-e", f"{live}^{{commit}}"], capture_output=True)
            if known.returncode == 0:
                break
            if attempt == 0:
                subprocess.run(["git", "fetch", "--quiet", "origin", "main"], capture_output=True, timeout=120)
        else:
            return False
        ancestor = subprocess.run(["git", "merge-base", "--is-ancestor", expected, live], capture_output=True)
        return ancestor.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def wait_until_live(expected: str | None, timeout: float) -> dict:
    """Poll /healthz until the site is ready and, when a commit is expected, serving it. Returns the health body."""
    started = time.monotonic()
    seen = "no answer"
    while True:
        try:
            health = request("/healthz", timeout=15)
        except urllib.error.HTTPError as exc:  # 503 while the copilot loads: the body still says which commit
            try:
                health = json.load(exc)
            except ValueError:
                health = {}
        except (OSError, ValueError):
            health = {}
        if health:
            live = health.get("commit")
            seen = f"ok={health.get('ok')} commit={live}"
            if health.get("ok"):
                if expected is None:
                    return health
                if same_commit(expected, live):
                    notice("live revision", f"{BASE} serves {live} after {time.monotonic() - started:.0f} s")
                    return health
                if live and contains(expected, live):
                    notice("live revision", f"{BASE} serves {live}, a later commit that contains {expected[:7]}")
                    return health
        if time.monotonic() - started >= timeout:
            wanted = f"commit {expected}" if expected else "a healthy answer"
            raise RuntimeError(f"Timed out after {timeout:.0f} s waiting for {wanted}; the site last said: {seen}")
        time.sleep(10)


def check_model_path(health: dict) -> None:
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
        result = {
            "question": question,
            "result": actual,
            "reference": expected,
            "llm": answer["llm"],
            "cached": answer.get("cached", False),
            "latency_s": round(elapsed, 2),
            "status": "PASS",
        }
        print(json.dumps(result), flush=True)
        notice("live answer", json.dumps(result, separators=(",", ":")))
    assert fresh, "Both queries were cached; no fresh model execution verified"
    summary = f"{len(CASES)} matching reference results; {fresh} fresh non-fallback queries; provider {health['llm']}"
    print(f"PASS: {summary}.", flush=True)
    notice("live model path", summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--expect-commit", default="", help="wait until the live site reports this commit")
    parser.add_argument("--revision-only", action="store_true", help="check the revision and stop: no model call")
    parser.add_argument("--timeout", type=float, default=None, help="seconds to wait for the site (and commit)")
    args = parser.parse_args()
    expected = args.expect_commit.strip().lower() or None
    if args.revision_only and not expected:
        parser.error("--revision-only needs --expect-commit")
    timeout = args.timeout if args.timeout is not None else (1500 if expected else 150)
    health = wait_until_live(expected, timeout)
    if not args.revision_only:
        check_model_path(health)


if __name__ == "__main__":
    main()
