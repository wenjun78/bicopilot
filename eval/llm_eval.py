"""Model-path evaluation: execution accuracy, judged answer quality, latency, tokens and cost.

Runs the questions in eval/questions.jsonl through the configured model (not the deterministic compiler),
compares each result with the gold SQL, and has a judge model score the answers with DeepEval: answer
correctness against the gold rows, faithfulness to the rows the copilot returned, and answer relevancy.
Writes eval/llm_report.md and eval/llm_report.json.

    pip install -e ".[eval]"
    LLM_PROVIDER=openai LLM_API_KEY=... python eval/llm_eval.py --limit 10      # a first, cheap pass
    LLM_PROVIDER=openai LLM_API_KEY=... python eval/llm_eval.py                 # all 60 questions
    python eval/llm_eval.py --allow-fake --no-judge                             # smoke-test the harness, no key

A full run makes several hundred model calls: the agents' own, plus about three per metric per answer for the
judge. Set LLM_PRICE_INPUT_PER_MTOK and LLM_PRICE_OUTPUT_PER_MTOK to get the cost per question in the report
(the judge's calls are not part of that cost; the rates are applied to every token, without cached-input
discounts, and the report states them). The judge runs on the agents' endpoint with their request settings,
so a judge model named with EVAL_JUDGE_MODEL must accept LLM_REASONING_EFFORT as the agents' model does.
Exit code 1 if execution accuracy is below --min-exec, a metric's mean score is below --min-score, or the judge
failed on every answer; 2 if the run cannot start (no model, or DeepEval missing).

With Langfuse configured (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, optionally LANGFUSE_BASE_URL) every
question is traced, and after the run the traces are read back through Langfuse's API: the report sets the
model calls and tokens Langfuse recorded beside the run's own count of them. The judge's calls are not traced.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from bicopilot.config import Settings
from bicopilot.disclosure import redact
from bicopilot.evaluation import (
    METRICS,
    Case,
    DeepEvalScorer,
    Scorer,
    make_judge,
    render_report,
    run,
    summarise,
    to_json,
)
from bicopilot.service import Copilot
from bicopilot.tracing import LANGFUSE_CLOUD, LangfuseReader, read_session, summarise_observations

HERE = Path(__file__).resolve().parent


def show(case: Case) -> None:
    ok = case.exec_ok if case.exec_ok is not None else case.status_ok
    scores = " ".join(f"{name}={'error' if s.score is None else f'{s.score:.2f}'}" for name, s in case.scores.items())
    detail = f"  - {case.detail}" if case.detail else ""
    print(
        f"[{'PASS' if ok else 'FAIL'}] #{case.id:02d} {case.question}  "
        f"({case.status}, {case.total_ms}ms){'  ' + scores if scores else ''}{detail}",
        flush=True,
    )


def prices_label(settings: Settings) -> str:
    """The rates behind the cost figures, so a reader can redo the sum; or that there are none."""
    rate_in, rate_out = settings.llm_price_input_per_mtok, settings.llm_price_output_per_mtok
    if not (rate_in or rate_out):
        return "not configured, so the report has no cost figures"
    return (
        f"${rate_in:g} in, ${rate_out:g} out per million tokens, applied to every token "
        "(cached-input discounts are not applied)"
    )


def run_label(env: Mapping[str, str] | None = None) -> str | None:
    """Which CI run produced the report. GitHub Actions sets these variables; elsewhere there is no run to name."""
    env = os.environ if env is None else env
    number, run_id = env.get("GITHUB_RUN_NUMBER"), env.get("GITHUB_RUN_ID")
    if not (number and run_id):
        return None
    name = env.get("GITHUB_WORKFLOW") or "workflow"
    label = f"{name} run {number}"
    server, repository = env.get("GITHUB_SERVER_URL"), env.get("GITHUB_REPOSITORY")
    if server and repository:
        label = f"[{label}]({server}/{repository}/actions/runs/{run_id})"
    sha = env.get("GITHUB_SHA") or ""
    return f"GitHub Actions, {label}" + (f", commit `{sha[:7]}`" if sha else "")


def traced_summary(settings: Settings, session: str, cases: list[Case], wait: float) -> dict:
    """What Langfuse holds for this run, beside the run's own count of the same model calls. A read-back that
    fails is reported, not raised: the evaluation itself has already finished."""
    own = {
        "questions": len(cases),
        "model_calls": sum(int(c.usage.get("model_calls") or 0) for c in cases),
        "input_tokens": sum(int(c.usage.get("input_tokens") or 0) for c in cases),
        "output_tokens": sum(int(c.usage.get("output_tokens") or 0) for c in cases),
    }
    out = {
        "session": session,
        "environment": settings.langfuse_environment,
        "server": urlparse(settings.langfuse_base_url or LANGFUSE_CLOUD).netloc,
        "own": own,
    }
    try:
        reader = LangfuseReader.from_settings(settings)
        out["version"] = reader.health().get("version")
        observations = read_session(
            reader, session, traces=own["questions"], model_calls=own["model_calls"], timeout=wait
        )
        out["langfuse"] = summarise_observations(observations)
    except Exception as exc:
        out["error"] = redact(f"{type(exc).__name__}: {exc}")[:200]  # the report is published
    return out


def question_set(path: Path) -> str:
    """The question file as the README names it: relative to the repository when it is inside it."""
    try:
        return path.resolve().relative_to(HERE.parent).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Evaluate the model path: execution accuracy, judged answers, latency, cost."
    )
    ap.add_argument("--limit", type=int, help="only the first N questions")
    ap.add_argument("--only", type=int, nargs="*", help="question ids to run")
    ap.add_argument("--metrics", nargs="*", default=list(METRICS), choices=METRICS, help="judged metrics to score")
    ap.add_argument("--threshold", type=float, default=0.7, help="score at which an answer passes a metric")
    ap.add_argument(
        "--judge-model", default="", help="model that scores the answers (default: EVAL_JUDGE_MODEL, else LLM_MODEL)"
    )
    ap.add_argument("--no-judge", action="store_true", help="skip the judge: execution accuracy, latency and cost only")
    ap.add_argument("--allow-fake", action="store_true", help="run on the deterministic compiler (harness smoke test)")
    ap.add_argument("--min-exec", type=float, default=0.0, help="fail if execution accuracy is below this")
    ap.add_argument("--min-score", type=float, default=0.0, help="fail if any metric's mean score is below this")
    ap.add_argument("--out", type=Path, default=HERE / "llm_report.md", help="Markdown report (JSON goes beside it)")
    ap.add_argument(
        "--questions", type=Path, default=HERE / "questions.jsonl", help="question file (held out: eval/holdout.jsonl)"
    )
    ap.add_argument(
        "--trace-wait", type=float, default=120.0, help="seconds to wait for Langfuse to return the run's traces"
    )
    args = ap.parse_args(argv)

    settings = Settings()
    copilot = Copilot(settings)
    on_model = copilot.llm.name != "fake"
    if not on_model and not args.allow_fake:
        print(
            "No model configured: set LLM_PROVIDER=openai and LLM_API_KEY, "
            "or pass --allow-fake --no-judge to smoke-test the harness.",
            file=sys.stderr,
        )
        return 2

    scorer, judge_label = Scorer(), "none (--no-judge)"
    if not args.no_judge:
        if not on_model:
            print("The judge needs a model too: add --no-judge when running with --allow-fake.", file=sys.stderr)
            return 2
        try:
            import deepeval

            judge = make_judge(settings, args.judge_model)
        except ImportError:
            print('DeepEval is not installed: pip install -e ".[eval]" (or pass --no-judge).', file=sys.stderr)
            return 2
        scorer = DeepEvalScorer(judge, args.metrics, args.threshold)
        judge_label = f"`{judge.get_model_name()}` via DeepEval {deepeval.__version__}"

    items = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        items = [i for i in items if i["id"] in args.only]
    if args.limit:
        items = items[: args.limit]

    started = datetime.now(UTC)
    session = f"llm-eval-{started:%Y%m%d-%H%M}"
    cases = run(copilot, items, scorer, session_id=session, on_case=show)
    copilot.tracer.flush()
    summary = summarise(cases, scorer)
    if copilot.tracer.name == "langfuse":
        summary["tracing"] = traced_summary(settings, session, cases, args.trace_wait)

    endpoint = urlparse(settings.llm_base_url).netloc if settings.llm_base_url else "api.openai.com"
    effort = (
        f", reasoning effort `{settings.llm_reasoning_effort.strip()}`" if settings.llm_reasoning_effort.strip() else ""
    )
    meta = {"Date": f"{started:%Y-%m-%d %H:%M} UTC"}
    if run_label():
        meta["Run"] = run_label()
    meta |= {
        "Model": f"`{settings.llm_model}` on {endpoint}{effort}"
        if on_model
        else "`fake`: the deterministic compiler, not a model result",
        "Judge": judge_label,
        "Prices": prices_label(settings),
        "Retrieval": f"embeddings `{settings.embedding_provider}`, reranker `{settings.reranker}`",
        "Warehouse": f"`{copilot.engine.dialect.name}`, vector backend `{copilot.retriever.backend}`, as-of {copilot.as_of}",
        "Tracing": f"{copilot.tracer.name}, session `{session}`" if copilot.tracer.name != "none" else "off",
        "Question set": f"`{question_set(args.questions)}`",
    }
    args.out.write_text(render_report(cases, summary, meta), encoding="utf-8")
    args.out.with_suffix(".json").write_text(
        json.dumps(to_json(cases, summary, meta), indent=2, default=str) + "\n", encoding="utf-8"
    )

    accuracy = summary["execution_accuracy"]
    overall = summary["performance"]["overall"]
    means = {name: m["mean"] for name, m in summary["metrics"].items()}
    line = f"\nexecution accuracy {'n/a' if accuracy is None else f'{accuracy:.1%}'} on {summary['with_gold']}"
    line += "".join(f" | {name} {'n/a' if mean is None else f'{mean:.2f}'}" for name, mean in means.items())
    if overall["p50_ms"] is not None:
        line += f" | p50 {overall['p50_ms'] / 1000:.1f}s p95 {overall['p95_ms'] / 1000:.1f}s"
    print(f"{line} | report -> {args.out}")

    failed = accuracy is not None and accuracy < args.min_exec
    failed = failed or any(mean is not None and mean < args.min_score for mean in means.values())
    silent = [m["label"] for m in summary["metrics"].values() if m["judge_errors"] and not m["scored"]]
    if silent:
        reason = next((s.reason for c in cases for s in c.scores.values() if s.score is None), "")
        print(
            f"The judge failed on every answer for: {', '.join(silent)}. Check EVAL_JUDGE_MODEL and "
            f"LLM_REASONING_EFFORT. First error: {reason}",
            file=sys.stderr,
        )
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
