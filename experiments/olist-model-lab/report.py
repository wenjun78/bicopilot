"""Turn the lab's JSON reports into what a reader needs: notices on the run and one RESULTS.md.

train.py writes model-lab-results/lora.json and qlora.json; serve.py writes olist-vllm.json. This script only
reads them. `--annotate` prints each report's key figures as a GitHub notice, so a run can be read back through
the API as well as on its page. `--markdown PATH` writes the tables a person reads, with the run they came from.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

RESULTS = Path("model-lab-results")
MODES = (("lora", "LoRA (FP32 base)"), ("qlora", "QLoRA (NF4 4-bit base)"))

HOW_TO_READ = """\
## How to read this

- **Scale.** A 0.5B-parameter public model, trained and served on a CPU runner. Nothing here says how a 7B
  model on a GPU behaves.
- **The questions.** Twelve benchmark questions, fixed before training. They belong to the set the semantic
  compiler was developed against: a development set, not an unseen holdout. The 48 training pairs are written
  by the compiler for other states and quarters, and no benchmark question or reference query is among them.
- **Who writes the SQL.** In the first three sections the model writes it, from the question, the governed
  definitions and the resolved plan. In the application the compiler writes it; the graph test at the end runs
  the application that way, with the served model writing the analysis and the critique.
- **One run per mode**, with fixed seeds. Peak memory is the whole training process on a shared runner and
  moves by a few percent between runs.
- **The application is not changed by this.** Its deployed model path stays as it was; the lab reaches the
  graph through a setting (`LLM_VLLM_GUIDED_JSON`) that is off unless set.
"""


def load(name: str) -> dict | None:
    path = RESULTS / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def correct_ids(block: dict) -> list[int]:
    return sorted(case["id"] for case in block["cases"] if case["exec_ok"])


def execution(block: dict) -> dict:
    return {
        "questions": block["questions"],
        "valid_sql": block["valid_sql"],
        "correct": block["correct_results"],
        "correct_ids": correct_ids(block),
    }


def latencies(report: dict) -> list[float]:
    return sorted(case["latency_s"] for case in report["sql_execution"]["cases"] if "latency_s" in case)


def memory_saving(lora: dict | None, qlora: dict | None) -> float | None:
    """How far QLoRA's peak process memory sits below LoRA's, in percent."""
    if not lora or not qlora:
        return None
    return 100 * (1 - qlora["peak_process_rss_mib"] / lora["peak_process_rss_mib"])


# ----- notices


def notice(title: str, payload: dict) -> None:
    print(f"::notice title={title}::{json.dumps(payload, separators=(',', ':'))}", flush=True)


def annotate() -> None:
    lora, qlora, vllm = load("lora"), load("qlora"), load("olist-vllm")
    if not (lora or qlora or vllm):
        print(f"::warning title=lab::no report was written to {RESULTS}/", flush=True)
        return
    for report in (lora, qlora):
        if not report:
            continue
        mode = report["mode"]
        notice(
            f"lab {mode} training",
            {
                "model": report["model"],
                "revision": str(report["model_revision"])[:12],
                "train_examples": report["train_examples"],
                "optimizer_steps": report["optimizer_steps"],
                "trainable_parameters": report["trainable_parameters"],
                "total_parameters": report["total_logical_parameters"],
                "trainable_percent": round(report["trainable_percent"], 4),
                "nf4_layers": report["nf4_layers"],
                "double_quantization": report["double_quantization"],
                "adapter_tensors_updated": report["adapter_tensors_updated"],
                "frozen_tensors_unchanged": report["frozen_tensors_unchanged"],
                "heldout_loss": [round(report["heldout_loss_before"], 4), round(report["heldout_loss_after"], 4)],
                "train_loss": [round(report["train_loss_first"], 4), round(report["train_loss_last"], 4)],
                "peak_rss_mib": round(report["peak_process_rss_mib"]),
                "wall_seconds": round(report["wall_seconds"]),
            },
        )
        notice(
            f"lab {mode} execution",
            {"base": execution(report["base_execution"]), "adapted": execution(report["adapted_execution"])},
        )
    if vllm:
        times = latencies(vllm)
        native = vllm.get("native_bicopilot_graph", {})
        notice(
            "lab vllm serving",
            {
                "served_model": vllm["served_model"],
                "requests": vllm["inference_requests"],
                "sql": execution(vllm["sql_execution"]),
                "peak_running_requests": vllm["peak_running_requests"],
                "peak_kv_cache_usage_fraction": round(vllm["peak_kv_cache_usage_fraction"], 4),
                "prefix_cache_hit_tokens": vllm["prefix_cache_hit_tokens"],
                "prefix_cache_queried_tokens": vllm["prefix_cache_queried_tokens"],
                "prefix_cache_hit_percent": vllm["prefix_cache_hit_percent"],
                "concurrent_output_tokens_per_second": round(vllm["concurrent_output_tokens_per_second"], 2),
                "latency_s_median": round(times[len(times) // 2], 2) if times else None,
                "latency_s_max": round(times[-1], 2) if times else None,
            },
        )
        notice(
            "lab vllm native graph",
            {
                "questions": native.get("questions"),
                "verified_real_model_answers": native.get("verified_real_model_answers"),
                "guided_json": native.get("guided_json"),
                "fake_fallback_enabled": native.get("fake_fallback_enabled"),
                "cases": [
                    {key: case.get(key) for key in ("id", "exec_ok", "status", "model_calls", "llm")}
                    for case in native.get("cases", [])
                ],
            },
        )


# ----- RESULTS.md


def ids(values: list[int]) -> str:
    return ", ".join(str(value) for value in values) if values else "none"


def run_line() -> str:
    env = os.environ
    now = datetime.now(UTC)
    when = f"{now.day} {now:%B %Y}"
    run_id = env.get("GITHUB_RUN_ID")
    if not run_id:
        return f"Local run, {when}."
    url = (
        f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env.get('GITHUB_REPOSITORY', '')}/actions/runs/{run_id}"
    )
    return (
        f"Run {env.get('GITHUB_RUN_NUMBER', '?')} ([Actions run {run_id}]({url})), "
        f"commit `{env.get('GITHUB_SHA', '')[:7]}`, {when}, on a GitHub-hosted runner without a GPU."
    )


def sql_section(reports: dict[str, dict | None]) -> list[str]:
    lines = [
        "## Model-written SQL, before and after training",
        "",
        "Each query the model wrote went through the application's SQL guard, ran on the 99,441-order Olist",
        "warehouse and was compared with the reference query's rows by the benchmark's own comparator.",
        "",
        "| | Valid SQL before | Right rows before | Valid SQL after | Right rows after |",
        "|---|---|---|---|---|",
    ]
    answered = []
    for mode, label in MODES:
        report = reports[mode]
        if not report:
            lines.append(f"| {label} | not produced in this run | | | |")
            continue
        base, adapted = report["base_execution"], report["adapted_execution"]
        total = adapted["questions"]
        lines.append(
            f"| {label} | {base['valid_sql']} of {total} | {base['correct_results']} of {total} "
            f"| {adapted['valid_sql']} of {total} | **{adapted['correct_results']} of {total}** |"
        )
        answered.append(f"{label.split(' ')[0]}: {ids(correct_ids(adapted))}")
    if answered:
        lines += ["", "Questions with the right rows after training, by benchmark id. " + ". ".join(answered) + "."]
    return lines


def training_section(reports: dict[str, dict | None]) -> list[str]:
    def cell(report: dict | None, render) -> str:
        return render(report) if report else "not produced"

    rows = [
        ("Base model", lambda r: f"`{r['model']}` at `{str(r['model_revision'])[:12]}`"),
        (
            "Trainable parameters",
            lambda r: (
                f"{r['trainable_parameters']:,} of {r['total_logical_parameters']:,} ({r['trainable_percent']:.4f}%)"
            ),
        ),
        (
            "4-bit NF4 layers",
            lambda r: f"{r['nf4_layers']} (double quantisation)" if r["double_quantization"] else str(r["nf4_layers"]),
        ),
        ("Training pairs / optimiser steps", lambda r: f"{r['train_examples']} / {r['optimizer_steps']}"),
        ("Training loss, first to last step", lambda r: f"{r['train_loss_first']:.4f} to {r['train_loss_last']:.4f}"),
        (
            "Loss on the 12 reference queries, before to after",
            lambda r: f"{r['heldout_loss_before']:.4f} to {r['heldout_loss_after']:.4f}",
        ),
        (
            "Adapter tensors updated / frozen tensors unchanged",
            lambda r: f"{r['adapter_tensors_updated']} / {r['frozen_tensors_unchanged']}",
        ),
        ("Peak process memory", lambda r: f"{r['peak_process_rss_mib']:,.0f} MiB"),
        ("Wall time, with both evaluations", lambda r: f"{r['wall_seconds']:,.0f} s"),
    ]
    lines = ["## Training", "", "| | LoRA | QLoRA |", "|---|---|---|"]
    for label, render in rows:
        lines.append(f"| {label} | {cell(reports['lora'], render)} | {cell(reports['qlora'], render)} |")
    saving = memory_saving(reports["lora"], reports["qlora"])
    if saving is not None:
        lines += ["", f"QLoRA's peak process memory was {saving:.0f}% below LoRA's in this run."]
    return lines


def serving_section(vllm: dict | None) -> list[str]:
    lines = ["## The merged LoRA checkpoint served by vLLM", ""]
    if not vllm:
        return lines + ["Not produced in this run."]
    sql = vllm["sql_execution"]
    times = latencies(vllm)
    cache = vllm["prefix_cache_hit_percent"]
    lines += [
        "The LoRA adapter is merged into the FP32 weights and served by vLLM's CPU image through its",
        "OpenAI-compatible API, with prefix caching on. One warm-up request, four sent at once, then the rest.",
        "",
        "| | |",
        "|---|---|",
        f"| Requests | {vllm['inference_requests']} |",
        f"| Right rows through the server | {sql['correct_results']} of {sql['questions']} (ids {ids(correct_ids(sql))}) |",
        f"| Most requests running at once | {vllm['peak_running_requests']:.0f} |",
        (
            f"| Prefix cache, over the four concurrent requests | {vllm['prefix_cache_hit_tokens']:,.0f} of "
            f"{vllm['prefix_cache_queried_tokens']:,.0f} prompt tokens reused"
            + (f" ({cache:.2f}%) |" if cache is not None else " |")
        ),
        f"| Peak KV-cache use | {100 * vllm['peak_kv_cache_usage_fraction']:.1f}% of the cache |",
        f"| Output with four requests in flight | {vllm['concurrent_output_tokens_per_second']:.1f} tokens a second |",
    ]
    if times:
        lines.append(f"| Latency per request | median {times[len(times) // 2]:.1f} s, longest {times[-1]:.1f} s |")
    return lines


def graph_section(vllm: dict | None) -> list[str]:
    native = (vllm or {}).get("native_bicopilot_graph")
    lines = ["## BI Copilot's own graph on the served model", ""]
    if not native:
        return lines + ["Not produced in this run."]
    lines += [
        f"{native['verified_real_model_answers']} of {native['questions']} questions were answered with the right rows by",
        "the application's LangGraph path talking to the served model, with JSON-schema constrained output and the",
        "fallback to the built-in model switched off. The SQL here is the compiler's, as in the application.",
        "",
        "| Benchmark id | Status | Right rows | Model calls |",
        "|---|---|---|---|",
    ]
    for case in native["cases"]:
        right = "yes" if case.get("exec_ok") else "no"
        lines.append(f"| {case.get('id')} | {case.get('status')} | {right} | {case.get('model_calls', 0)} |")
    return lines


def markdown() -> str:
    reports = {"lora": load("lora"), "qlora": load("qlora")}
    vllm = load("olist-vllm")
    lines = [
        "# Model lab results",
        "",
        run_line(),
        "",
        "Written by `experiments/olist-model-lab/report.py` from the JSON files beside it; nothing is typed in by hand.",
        "",
    ]
    if not (reports["lora"] or reports["qlora"] or vllm):
        return "\n".join(lines + ["No report was produced in this run.", ""])
    for section in (sql_section(reports), training_section(reports), serving_section(vllm), graph_section(vllm)):
        lines += section + [""]
    return "\n".join(lines) + "\n" + HOW_TO_READ


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotate", action="store_true", help="print each report's key figures as a notice")
    parser.add_argument("--markdown", type=Path, help="write RESULTS.md here")
    args = parser.parse_args()
    if args.annotate:
        annotate()
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown(), encoding="utf-8")
        print(f"wrote {args.markdown}")


if __name__ == "__main__":
    main()
