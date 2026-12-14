"""Serve the trained Olist LoRA checkpoint through real vLLM and test the BI Copilot pipeline."""

from __future__ import annotations

import concurrent.futures
import json
import re
import time
import urllib.request
from pathlib import Path

from olist_task import datasets, messages, score, summary, warehouse

from bicopilot.config import Settings
from bicopilot.evaluation import run_case
from bicopilot.service import Copilot

URL = "http://127.0.0.1:8000"
SERVED = "bicopilot-olist-lora"


def request(path, payload=None, timeout=240):
    req = urllib.request.Request(
        URL + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read().decode()


def metric(name):
    raw = request("/metrics", timeout=10)
    values = []
    for line in raw.splitlines():
        match = re.match(r"^" + re.escape(name) + r"(?:_total)?(?:\{[^}]*\})?\s+([\d.eE+\-]+)", line)
        if match:
            values.append(float(match.group(1)))
    if not values:
        raise AssertionError(f"Missing Prometheus metric: {name}")
    return sum(values)


def main():
    deadline = time.monotonic() + 600
    while True:
        try:
            request("/health", timeout=5)
            break
        except Exception as exc:
            if time.monotonic() >= deadline:
                raise RuntimeError("vLLM not healthy") from exc
            time.sleep(3)
    assert SERVED in [m["id"] for m in json.loads(request("/v1/models"))["data"]]
    settings, engine, sem = warehouse()
    _, heldout = datasets(settings, engine, sem)

    def complete(item):
        started = time.monotonic()
        out = json.loads(
            request(
                "/v1/chat/completions",
                {"model": SERVED, "messages": messages(sem, item), "temperature": 0, "max_tokens": 160},
            )
        )
        generated = out["choices"][0]["message"]["content"] or ""
        assert out["usage"]["completion_tokens"] > 0
        return {
            **score(settings, engine, item, generated),
            "latency_s": time.monotonic() - started,
            "completion_tokens": out["usage"]["completion_tokens"],
        }

    warmup = complete(heldout[0])
    hits_before, queries_before = metric("vllm:prefix_cache_hits"), metric("vllm:prefix_cache_queries")
    peak, cache_peak = 0, 0
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(complete, x) for x in heldout[1:5]]
        while not all(f.done() for f in futures):
            peak = max(peak, metric("vllm:num_requests_running"))
            cache_peak = max(cache_peak, metric("vllm:kv_cache_usage_perc"))
            time.sleep(0.2)
        concurrent_cases = [f.result() for f in futures]
    elapsed = time.monotonic() - start
    hits, queried = metric("vllm:prefix_cache_hits") - hits_before, metric("vllm:prefix_cache_queries") - queries_before
    cases = [warmup, *concurrent_cases] + [complete(item) for item in heldout[5:]]
    server = {
        "served_model": SERVED,
        "warehouse_orders": 99441,
        "inference_requests": len(cases),
        "sql_execution": summary(cases),
        "peak_running_requests": peak,
        "peak_kv_cache_usage_fraction": cache_peak,
        "prefix_cache_hit_tokens": hits,
        "prefix_cache_queried_tokens": queried,
        "prefix_cache_hit_percent": 100 * hits / queried if queried else None,
        "concurrent_output_tokens_per_second": sum(x["completion_tokens"] for x in concurrent_cases) / elapsed,
    }
    print("OLIST_VLLM_SQL_RESULT " + json.dumps(server), flush=True)
    # Use the native LangGraph/OpenAILLM stack with opt-in vLLM structured generation. No fallback is permitted.
    # Fast-path SQL comes from the semantic compiler as in production; the model handles analysis and critique.
    copilot = Copilot(
        Settings(
            _env_file=None,
            llm_provider="openai",
            llm_api_key="local-test-key",
            llm_base_url=URL + "/v1",
            llm_model=SERVED,
            llm_reasoning_effort="",
            llm_temperature=0.0,
            llm_timeout_s=180,
            llm_fallback_to_fake=False,
            llm_vllm_guided_json=True,
            embedding_provider="hash",
            reranker="lexical",
        )
    )
    native = []
    # Fixed original four cases, including the previously failing SP customer query.
    for item in heldout[:4]:
        try:
            case = run_case(copilot, item, session_id="olist-vllm-native")
            native.append(
                {
                    "id": case.id,
                    "exec_ok": case.exec_ok,
                    "status": case.status,
                    "model_calls": case.usage.get("model_calls"),
                    "llm": case.llm,
                    "detail": case.detail,
                }
            )
        except Exception as exc:
            native.append({"id": item["id"], "exec_ok": False, "status": "error", "detail": str(exc)[:300]})
    verified = sum(
        x.get("exec_ok") is True and x.get("model_calls", 0) > 0 and x.get("llm") == "openai" for x in native
    )
    server["native_bicopilot_graph"] = {
        "questions": len(native),
        "verified_real_model_answers": verified,
        "cases": native,
        "guided_json": True,
        "fake_fallback_enabled": False,
    }
    Path("model-lab-results/olist-vllm.json").write_text(json.dumps(server, indent=2) + "\n")
    print("OLIST_VLLM_RESULT " + json.dumps(server), flush=True)
    assert peak >= 2 and cache_peak > 0 and 0 < hits <= queried, "Batching/prefix cache not verified"
    assert verified == len(native), "Native graph integration incomplete; inspect case results"


if __name__ == "__main__":
    main()
