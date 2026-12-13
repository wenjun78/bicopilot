"""The check CI runs against the Langfuse that deploy/langfuse/up.sh started. It works against any Langfuse
whose keys are in LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL.

  1. the server answers and reports its version
  2. evaluation questions are asked with tracing on (the deterministic model unless one is configured, so the
     check needs no model key and costs nothing)
  3. every question's trace is read back through Langfuse's API and compared with what the copilot recorded
     itself: one trace per question, named after the agent, in this run's session, with its tags and its
     environment, every observation finished, and an observation for every step of the copilot's own trace

Run it from the repository root: `python deploy/langfuse/check.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
IN_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


def load_local_env() -> None:
    """Outside CI the keys of the instance up.sh started are in deploy/langfuse/.env."""
    env_file = HERE / ".env"
    if os.environ.get("LANGFUSE_PUBLIC_KEY") or not env_file.exists():
        return
    values = dict(
        line.split("=", 1) for line in env_file.read_text().splitlines() if "=" in line and not line.startswith("#")
    )
    os.environ["LANGFUSE_PUBLIC_KEY"] = values["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"]
    os.environ["LANGFUSE_SECRET_KEY"] = values["LANGFUSE_INIT_PROJECT_SECRET_KEY"]
    os.environ.setdefault("LANGFUSE_BASE_URL", f"http://localhost:{os.environ.get('LANGFUSE_PORT', '3000')}")


def note(title: str, message: str) -> None:
    """A line in the log, and an annotation on the run under GitHub Actions."""
    print(f"{title}: {message}", flush=True)
    if IN_ACTIONS:
        print(f"::notice title={title}::{message}", flush=True)


def fail(message: str, detail: str = "") -> int:
    print(f"FAILED: {message}\n{detail}", file=sys.stderr, flush=True)
    if IN_ACTIONS:
        body = f"{message}\n{detail}"[:3600].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::error title=Langfuse check::{body}", flush=True)
    return 1


def pick_questions(count: int) -> list[dict[str, Any]]:
    """The first evaluation question of every expected outcome (answered, clarify, refused, greeting, meta),
    so every route through the graph is traced, then the next ones in file order up to `count`."""
    lines = (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    every = [json.loads(line) for line in lines if line.strip()]
    first: dict[str, dict[str, Any]] = {}
    for item in every:
        first.setdefault(item["expected_status"], item)
    chosen = list(first.values())[:count]
    texts = {item["question"] for item in chosen}
    for item in every:
        if len(chosen) >= count:
            break
        if item["question"] not in texts:  # a repeated question would be a cache hit, which has no trace
            texts.add(item["question"])
            chosen.append(item)
    return sorted(chosen, key=lambda item: item["id"])


def trace_problem(asked: Mapping[str, Any], observations: list[dict[str, Any]], expect: Mapping[str, Any]) -> str:
    """Why this trace is not yet what the copilot recorded; empty when it is."""
    from bicopilot.tracing import missing_steps

    if not observations:
        return "nothing has arrived"
    missing = missing_steps(asked["steps"], observations)
    if missing:
        return f"no observation for the steps {', '.join(missing)}"
    roots = [o for o in observations if not o.get("parentObservationId")]
    if len(roots) != 1:
        return f"{len(roots)} root observations instead of 1"
    root = roots[0]
    if root.get("traceName") != expect["name"]:
        return f"the trace is named {root.get('traceName')!r}, not {expect['name']!r}"
    unfinished = [o.get("name") for o in observations if not o.get("endTime")]
    if unfinished:
        return f"unfinished observations: {', '.join(map(str, unfinished[:5]))}"
    for key in ("sessionId", "environment"):
        other = sorted({str(o.get(key)) for o in observations if o.get(key) != expect[key]})
        if other:
            return f"{key} is {', '.join(other[:3])} on some observations, not {expect[key]!r}"
    tags = set(root.get("tags") or [])
    if not set(expect["tags"]) <= tags:
        return f"tags {sorted(tags)} do not include {sorted(expect['tags'])}"
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ask questions with tracing on and read every trace back from Langfuse.")
    ap.add_argument("--questions", type=int, default=8, help="how many evaluation questions to ask")
    ap.add_argument("--timeout", type=float, default=240.0, help="seconds to wait for the traces to be readable")
    args = ap.parse_args(argv)

    load_local_env()
    os.environ.setdefault("LANGFUSE_ENVIRONMENT", "ci")

    from bicopilot.config import Settings
    from bicopilot.service import Copilot
    from bicopilot.tracing import LangfuseReader, summarise_observations

    settings = Settings()
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return fail(
            "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are not set; start the stack with deploy/langfuse/up.sh"
        )
    reader = LangfuseReader.from_settings(settings)
    try:
        health = reader.health()
    except (OSError, ValueError) as exc:
        return fail(f"Langfuse does not answer at {reader.base_url}", f"{type(exc).__name__}: {exc}")

    copilot = Copilot(settings)
    if copilot.tracer.name != "langfuse":
        return fail(
            'tracing is off although the keys are set; is the `trace` extra installed (pip install -e ".[trace]")?'
        )

    items = pick_questions(args.questions)

    session = f"langfuse-check-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    expect = {
        "name": settings.agent_name,
        "sessionId": session,
        "environment": settings.langfuse_environment,
        "tags": ["role:analyst", f"llm:{copilot.llm.name}"],
    }
    asked: list[dict[str, Any]] = []
    for item in items:
        result = copilot.ask(item["question"], session_id=session)
        if not result.get("trace_id"):
            return fail(f"question {item['id']} ({item['question']!r}) came back without a trace id")
        asked.append(
            {
                "id": item["id"],
                "status": result["status"],
                "trace_id": result["trace_id"],
                "steps": [event["node"] for event in result["trace"]],
            }
        )
    copilot.tracer.flush()
    steps = sum(len(a["steps"]) for a in asked)
    outcomes = Counter(a["status"] for a in asked)
    print(
        f"Asked {len(asked)} questions on `{copilot.llm.name}` ({steps} steps), session {session}: "
        + ", ".join(f"{n} {status}" for status, n in sorted(outcomes.items())),
        flush=True,
    )

    # Ingestion is asynchronous (API -> object store -> queue -> worker -> ClickHouse), so poll.
    started = time.monotonic()
    pending = {a["trace_id"]: a for a in asked}
    problems: dict[str, str] = {}
    found: dict[str, list[dict[str, Any]]] = {}
    while pending:
        for trace_id, a in list(pending.items()):
            try:
                observations = reader.observations(trace_id=trace_id)
            except (OSError, ValueError) as exc:
                problems[trace_id] = f"could not be read: {type(exc).__name__}: {exc}"
                continue
            problem = trace_problem(a, observations, expect)
            if problem:
                problems[trace_id] = problem
            else:
                found[trace_id] = observations
                problems.pop(trace_id, None)
                del pending[trace_id]
        if pending:
            if time.monotonic() - started >= args.timeout:
                break
            time.sleep(3)
    waited = time.monotonic() - started

    if pending:
        lines = [f"question {a['id']} (trace {tid[:8]}): {problems.get(tid, 'not read')}" for tid, a in pending.items()]
        return fail(
            f"{len(pending)} of {len(asked)} traces were not complete in Langfuse {health.get('version', '?')} "
            f"after {waited:.0f}s",
            "\n".join(lines[:10]),
        )

    everything = [o for observations in found.values() for o in observations]
    totals = summarise_observations(everything)
    kinds = Counter(str(o.get("type") or "?").lower() for o in everything)
    note(
        "Langfuse traces",
        f"{len(asked)} questions asked ({', '.join(f'{n} {status}' for status, n in sorted(outcomes.items()))}), "
        f"{totals['traces']} traces and {totals['observations']} observations read back from Langfuse "
        f"{health.get('version', '?')} within {waited:.0f}s of the flush",
    )
    note(
        "Langfuse steps",
        f"all {steps} steps the copilot recorded have an observation in their trace; every trace is named "
        f"{expect['name']}, in session {session}, environment {expect['environment']}, tagged {', '.join(expect['tags'])}; "
        f"observation types: {', '.join(f'{n} {kind}' for kind, n in sorted(kinds.items()))}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
