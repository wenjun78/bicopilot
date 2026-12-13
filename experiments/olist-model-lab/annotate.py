"""Print the lab's key figures as GitHub annotations, so a run can be read back through the API.

The reports in model-lab-results/ go to the step summary, which only the web page shows. One
`::notice` per report carries the figures a reader needs to check a claim: what was trained, how
many of the fixed questions returned the right rows before and after, and what the server measured.
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS = Path("model-lab-results")


def execution(block: dict) -> dict:
    return {
        "questions": block["questions"],
        "valid_sql": block["valid_sql"],
        "correct": block["correct_results"],
        "correct_ids": sorted(case["id"] for case in block["cases"] if case["exec_ok"]),
    }


def notice(title: str, payload: dict) -> None:
    print(f"::notice title={title}::{json.dumps(payload, separators=(',', ':'))}", flush=True)


def training(report: dict) -> None:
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


def serving(report: dict) -> None:
    cases = report["sql_execution"]["cases"]
    latencies = sorted(case["latency_s"] for case in cases if "latency_s" in case)
    native = report.get("native_bicopilot_graph", {})
    notice(
        "lab vllm serving",
        {
            "served_model": report["served_model"],
            "requests": report["inference_requests"],
            "sql": execution(report["sql_execution"]),
            "peak_running_requests": report["peak_running_requests"],
            "peak_kv_cache_usage_fraction": round(report["peak_kv_cache_usage_fraction"], 4),
            "prefix_cache_hit_tokens": report["prefix_cache_hit_tokens"],
            "prefix_cache_queried_tokens": report["prefix_cache_queried_tokens"],
            "prefix_cache_hit_percent": report["prefix_cache_hit_percent"],
            "concurrent_output_tokens_per_second": round(report["concurrent_output_tokens_per_second"], 2),
            "latency_s_median": round(latencies[len(latencies) // 2], 2) if latencies else None,
            "latency_s_max": round(latencies[-1], 2) if latencies else None,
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


def main() -> None:
    reports = sorted(RESULTS.glob("*.json"))
    if not reports:
        print("::warning title=lab::no report was written to model-lab-results/", flush=True)
        return
    for path in reports:
        report = json.loads(path.read_text(encoding="utf-8"))
        if "base_execution" in report:
            training(report)
        elif "sql_execution" in report:
            serving(report)


if __name__ == "__main__":
    main()
