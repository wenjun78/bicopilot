"""Latency, token and cost figures over recorded runs."""

from __future__ import annotations

import pytest

from bicopilot import perf


def _auth():
    return {"Authorization": "Bearer test-admin-token"}


def test_percentile_interpolates_between_ranks():
    assert perf.percentile([], 50) is None
    assert perf.percentile([7], 95) == 7
    assert perf.percentile([4, 1, 3, 2], 50) == 2.5
    assert perf.percentile(list(range(1, 101)), 95) == pytest.approx(95.05)


def _run(ms, *, llm="openai", status="answered", fast=False, cached=False, calls=2, cost=0.004):
    event = {"node": "sql.explore", "skipped": "confident resolution"} if fast else {"node": "sql.explore"}
    usage = {"model_calls": calls, "input_tokens": calls * 500, "output_tokens": calls * 100, "cost_usd": cost}
    return {"total_ms": ms, "llm": llm, "status": status, "cached": cached, "trace": [event], **usage}


def test_summary_separates_the_paths_and_leaves_cache_hits_out():
    rows = [
        _run(9000, fast=True),
        _run(11000, fast=True),
        _run(30000, calls=7, cost=0.03),
        _run(120, llm="fake", calls=0, cost=None),
        _run(5, cached=True),
        _run(40, status="greeting", calls=1),
    ]
    summary = perf.summarise(rows)
    assert (summary["questions"], summary["cache_hits"], summary["fallbacks"]) == (6, 1, 0)
    paths = {p["path"]: p for p in summary["paths"]}
    assert list(paths) == [perf.FULL, perf.FAST, perf.DETERMINISTIC, perf.OTHER]  # slowest first
    fast = paths[perf.FAST]
    assert (fast["n"], fast["p50_ms"], fast["model_calls"], fast["input_tokens"]) == (2, 10000, 2, 1000)
    assert paths[perf.FULL]["cost_usd"] == 0.03 and paths[perf.FULL]["model_calls"] == 7
    assert paths[perf.DETERMINISTIC]["cost_usd"] is None
    # one of the five fresh answers has no cost, so no overall mean is claimed
    assert summary["overall"]["n"] == 5 and summary["overall"]["cost_usd"] is None


def test_usage_nested_the_way_ask_returns_it_and_fallbacks_are_counted():
    row = {
        "total_ms": 800,
        "llm": "fake (fallback)",
        "status": "answered",
        "cached": False,
        "trace": [],
        "usage": {"model_calls": 1, "input_tokens": 300, "output_tokens": 0, "cost_usd": 0.0006},
    }
    summary = perf.summarise([row])
    assert summary["fallbacks"] == 1 and summary["paths"][0]["path"] == perf.DETERMINISTIC
    assert summary["overall"]["input_tokens"] == 300 and summary["overall"]["cost_usd"] == 0.0006


def test_report_reads_the_recorded_runs(copilot):
    copilot.cache.clear()
    assert copilot.ask("items sold by region 2017")["status"] == "answered"
    rows = perf.load_runs(copilot.engine)
    assert rows and {"total_ms", "model_calls", "cost_usd", "trace"} <= set(rows[-1])
    report = perf.render_markdown(perf.summarise(rows), source="Source: test run.")
    assert report.startswith("# Latency, tokens and cost") and "Source: test run." in report
    assert "p50" in report and perf.DETERMINISTIC in report and "not configured" in report


def test_empty_log_still_renders():
    report = perf.render_markdown(perf.summarise([]))
    assert "Questions: 0" in report and "p50 -" in report


def test_admin_performance_endpoint(client):
    assert client.get("/admin/api/performance").status_code == 401
    assert client.get("/admin/api/performance?days=365", headers=_auth()).status_code == 422
    data = client.get("/admin/api/performance?days=7", headers=_auth()).json()
    assert data["days"] == 7 and {"questions", "cache_hits", "overall", "paths"} <= set(data)
    assert {"p50_ms", "p95_ms", "model_calls", "cost_usd"} <= set(data["overall"])
