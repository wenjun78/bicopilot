"""Evaluation harness: execution accuracy of generated SQL against hand-written gold SQL.

For each question the copilot runs end to end (router -> planner -> SQL agent -> analyst -> critic).
Scoring:
- status accuracy: did the copilot answer / clarify / refuse as expected?
- execution accuracy: for answered questions, do the generated and gold result sets match
  (same columns ignoring order, same rows after rounding, order-sensitive when the gold has ORDER BY + LIMIT)?
Writes eval/report.md and prints a summary. Exit code 1 if execution accuracy < --min.

    python eval/run.py                 # fake LLM (deterministic compiler), SQLite
    LLM_PROVIDER=openai python eval/run.py --min 0.85

This is the gate CI runs on every push. `eval/llm_eval.py` is the model-path run: the same comparison plus
judged answer quality, latency, tokens and cost.

The default questions (eval/questions.jsonl) are the ones the compiler was developed against. The held-out set
is scored the same way, but it is reported and not gated, and its outcomes are recorded so that a change shows:

    python eval/run.py --questions eval/holdout.jsonl --report eval/holdout_report.md --pin eval/holdout_pin.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from bicopilot.config import Settings
from bicopilot.db import run_query
from bicopilot.evaluation import compare, is_ordered
from bicopilot.service import Copilot

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=float, default=0.0, help="fail if execution accuracy is below this")
    ap.add_argument("--only", type=int, nargs="*", help="question ids to run")
    ap.add_argument("--questions", type=Path, default=HERE / "questions.jsonl", help="question file to run")
    ap.add_argument("--report", type=Path, default=HERE / "report.md", help="where the Markdown report goes")
    ap.add_argument("--pin", type=Path, help="recorded outcome per question; fail when a question's outcome differs")
    ap.add_argument("--write-pin", action="store_true", help="record this run's outcomes in --pin instead")
    args = ap.parse_args()
    settings = Settings()
    copilot = Copilot(settings)
    items = [json.loads(line) for line in args.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        items = [i for i in items if i["id"] in args.only]
    results = []
    by_tag: dict[str, list[bool]] = defaultdict(list)
    for item in items:
        t0 = time.perf_counter()
        r = copilot.ask(item["question"])
        ms = int((time.perf_counter() - t0) * 1000)
        status_ok = r["status"] == item["expected_status"]
        exec_ok, detail = None, ""
        if item["gold_sql"]:
            if r["status"] == "answered":
                gold = run_query(copilot.engine, item["gold_sql"], settings.max_rows, settings.query_timeout_s)
                exec_ok, detail = compare(
                    r["columns"], r["rows"], gold.columns, gold.rows, is_ordered(item["gold_sql"])
                )
            else:
                exec_ok, detail = False, f"status {r['status']}: {r['answer'][:80]}"
        results.append(
            {
                **item,
                "status": r["status"],
                "status_ok": status_ok,
                "exec_ok": exec_ok,
                "detail": detail,
                "sql": r["sql"],
                "attempts": len(r["attempts"]),
                "ms": ms,
                "critic": (r.get("critic") or {}).get("verdict"),
            }
        )
        for tag in item["tags"]:
            if exec_ok is not None:
                by_tag[tag].append(exec_ok)
        mark = "PASS" if (exec_ok if exec_ok is not None else status_ok) else "FAIL"
        print(
            f"[{mark}] #{item['id']:02d} {item['question']}  ({r['status']}, {ms}ms){'  - ' + detail if detail else ''}"
        )

    scored = [x for x in results if x["exec_ok"] is not None]
    exec_acc = sum(1 for x in scored if x["exec_ok"]) / len(scored) if scored else 0.0
    status_acc = sum(1 for x in results if x["status_ok"]) / len(results)
    repaired = sum(1 for x in results if x["attempts"] > 1)
    lines = [
        "# Evaluation report",
        "",
        f"- LLM: `{copilot.llm.name}` - dialect: `{copilot.engine.dialect.name}` - vector backend: `{copilot.retriever.backend}` - as-of: {copilot.as_of}",
        f"- Question set: `{shown(args.questions)}` - questions: {len(results)} ({len(scored)} with gold SQL)",
        f"- **Execution accuracy: {exec_acc:.1%}** - status accuracy: {status_acc:.1%} - needed a repair loop: {repaired}",
        "",
        "## By tag",
        "",
        "| tag | n | execution accuracy |",
        "|---|---|---|",
    ]
    for tag, vals in sorted(by_tag.items()):
        lines.append(f"| {tag} | {len(vals)} | {sum(vals) / len(vals):.0%} |")
    lines += [
        "",
        "## Questions",
        "",
        "| # | question | expected | got | exec | ms | detail |",
        "|---|---|---|---|---|---|---|",
    ]
    for x in results:
        ex = "" if x["exec_ok"] is None else ("yes" if x["exec_ok"] else "NO")
        lines.append(
            f"| {x['id']} | {x['question']} | {x['expected_status']} | {x['status']} | {ex} | {x['ms']} | {x['detail'][:60]} |"
        )
    args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"\nexecution accuracy {exec_acc:.1%} on {len(scored)} | status accuracy {status_acc:.1%} on {len(results)} | report -> {shown(args.report)}"
    )
    if args.pin and not pinned(args.pin, results, args.write_pin):
        return 1
    return 0 if exec_acc >= args.min else 1


def shown(path: Path) -> str:
    """A path as the README writes it: relative to the repository when it is inside it."""
    try:
        return path.resolve().relative_to(HERE.parent).as_posix()
    except ValueError:
        return str(path)


def pinned(pin: Path, results: list[dict], write: bool) -> bool:
    """Do the outcomes still match the recorded ones? A figure quoted from a question set stays true only while
    every question still ends the way it did when the figure was written down."""
    now = {str(x["id"]): bool(x["status_ok"] if x["exec_ok"] is None else x["exec_ok"]) for x in results}
    if write:
        pin.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8")
        print(f"outcomes recorded -> {shown(pin)}")
        return True
    recorded = json.loads(pin.read_text(encoding="utf-8"))
    moved = sorted((k for k in now.keys() | recorded.keys() if now.get(k) != recorded.get(k)), key=int)
    if not moved:
        print(f"outcomes match {shown(pin)}")
        return True
    for k in moved:
        print(f"::error::question {k}: recorded {recorded.get(k)}, now {now.get(k)}")
    print(
        f"Outcomes differ from {shown(pin)}. If the change is meant, record it with --write-pin and correct every "
        "figure quoted from this set. A held-out question is not there to be fixed: once the compiler is changed "
        "for it, it belongs in eval/questions.jsonl and a new question takes its place."
    )
    return False


if __name__ == "__main__":
    sys.exit(main())
