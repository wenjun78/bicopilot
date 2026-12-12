"""Latency, token and cost figures over recorded runs.

    python -m bicopilot.perf --days 7                       # the questions in copilot_runs -> stdout
    python -m bicopilot.perf --days 30 --out docs/performance.md

`summarise` takes any list of run-like dicts (rows of copilot_runs, or the results `Copilot.ask` returned
during an evaluation), so the evaluation report and this command print the same figures the same way.
Cache hits are counted but left out of the latency figures: they call no model and would flatter them.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# The three ways a question can be answered, slowest first.
FULL, FAST, DETERMINISTIC = "model, full agent path", "model, fast path", "deterministic compiler"
OTHER = "no SQL (greeting, clarification, refusal)"
ORDER = [FULL, FAST, DETERMINISTIC, OTHER]


def percentile(values: Sequence[float], q: float) -> float | None:
    """q-th percentile (0-100) with linear interpolation between the two nearest ranks."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * q / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def _usage(row: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = row.get("usage")
    return nested if isinstance(nested, Mapping) else row


def path_of(row: Mapping[str, Any]) -> str:
    """Which path answered the question, read from what the run recorded."""
    if row.get("status") != "answered":
        return OTHER
    if str(row.get("llm") or "").startswith("fake"):
        return DETERMINISTIC
    for event in row.get("trace") or []:
        if event.get("node") == "sql.explore" and event.get("skipped") == "confident resolution":
            return FAST
    return FULL


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _figures(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ms = [float(r["total_ms"]) for r in rows if r.get("total_ms") is not None]
    usage = [_usage(r) for r in rows]
    costs = [float(u["cost_usd"]) for u in usage if u.get("cost_usd") is not None]
    return {
        "n": len(rows),
        "p50_ms": percentile(ms, 50),
        "p95_ms": percentile(ms, 95),
        "mean_ms": _mean(ms),
        "max_ms": max(ms) if ms else None,
        "model_calls": _mean([float(u.get("model_calls") or 0) for u in usage]),
        "input_tokens": _mean([float(u.get("input_tokens") or 0) for u in usage]),
        "output_tokens": _mean([float(u.get("output_tokens") or 0) for u in usage]),
        # Cost is reported only when every run in the group has one; a mean over a subset would mislead.
        "cost_usd": _mean(costs) if costs and len(costs) == len(rows) else None,
        "cost_usd_total": sum(costs) if costs and len(costs) == len(rows) else None,
    }


def summarise(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    fresh = [r for r in rows if not r.get("cached")]
    by_path: dict[str, list[Mapping[str, Any]]] = {}
    for r in fresh:
        by_path.setdefault(path_of(r), []).append(r)
    return {
        "questions": len(rows),
        "cache_hits": len(rows) - len(fresh),
        "fallbacks": sum(1 for r in fresh if "fallback" in str(r.get("llm") or "")),
        "overall": _figures(fresh),
        "paths": [{"path": p, **_figures(by_path[p])} for p in ORDER if p in by_path],
    }


def _s(ms: float | None) -> str:
    if ms is None:
        return "-"
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def _n(value: float | None, digits: int = 0) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def _usd(value: float | None) -> str:
    return "not configured" if value is None else f"${value:.4f}"


def markdown_lines(summary: Mapping[str, Any]) -> list[str]:
    """The headline figures and the per-path table, without a title (the evaluation report embeds these)."""
    overall = summary["overall"]
    lines = [
        f"- Questions: {summary['questions']} ({summary['cache_hits']} served from cache and left out below; "
        f"{summary['fallbacks']} fell back to the deterministic compiler)",
        f"- **Latency: p50 {_s(overall['p50_ms'])}, p95 {_s(overall['p95_ms'])}** (mean {_s(overall['mean_ms'])}, "
        f"max {_s(overall['max_ms'])}) over {overall['n']} questions",
        f"- **Cost per question: {_usd(overall['cost_usd'])}** - model calls {_n(overall['model_calls'], 1)}, "
        f"tokens in {_n(overall['input_tokens'])}, tokens out {_n(overall['output_tokens'])} (means)",
        "",
        "| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for p in summary["paths"]:
        lines.append(
            f"| {p['path']} | {p['n']} | {_s(p['p50_ms'])} | {_s(p['p95_ms'])} | {_s(p['mean_ms'])} | "
            f"{_n(p['model_calls'], 1)} | {_n(p['input_tokens'])} | {_n(p['output_tokens'])} | {_usd(p['cost_usd'])} |"
        )
    lines += [
        "",
        "Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint "
        "reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices "
        "in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.",
    ]
    return lines


def render_markdown(summary: Mapping[str, Any], *, title: str = "Latency, tokens and cost", source: str = "") -> str:
    lines = [f"# {title}", ""]
    if source:
        lines += [source, ""]
    return "\n".join(lines + markdown_lines(summary)) + "\n"


def load_runs(engine, since: datetime | None = None) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from .service import runs

    query = select(runs).order_by(runs.c.created_at)
    if since is not None:
        query = query.where(runs.c.created_at >= since)
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def main(argv: list[str] | None = None) -> int:
    from .config import Settings
    from .db import make_engine
    from .service import _add_missing_columns, metadata

    ap = argparse.ArgumentParser(description="Latency, token and cost figures over the questions in copilot_runs.")
    ap.add_argument("--days", type=int, default=7, help="look back this many days (0 = everything)")
    ap.add_argument("--out", type=Path, help="write the Markdown report here instead of printing it")
    args = ap.parse_args(argv)
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=args.days) if args.days else None
    engine = make_engine(Settings())
    metadata.create_all(engine)  # a database that has never answered a question has no runs table yet
    _add_missing_columns(engine)
    rows = load_runs(engine, since)
    window = f"the last {args.days} days" if args.days else "all recorded questions"
    report = render_markdown(
        summarise(rows),
        source=f"Source: `copilot_runs`, {window}, generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.",
    )
    if args.out:
        args.out.write_text(report, encoding="utf-8")
        print(f"{len(rows)} questions -> {args.out}")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
