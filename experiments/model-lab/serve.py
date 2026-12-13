"""Exercise a real vLLM OpenAI-compatible server, including prefix KV reuse and concurrent requests."""
from __future__ import annotations
import concurrent.futures
import json
import re
import time
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8000"
MODEL = "Qwen/Qwen2.5-Coder-0.5B-Instruct"


def request(path, payload=None, timeout=120):
    req = urllib.request.Request(URL + path, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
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


def complete(i):
    schema = "Schema: invoices(id INT, amount DECIMAL, customer_id INT). " * 16
    body = {"model": MODEL, "messages": [
        {"role": "system", "content": "Return a SQL query only. " + schema},
        {"role": "user", "content": f"Query {i}: show the total invoice amount."}],
        "temperature": 0.0, "max_tokens": 48, "ignore_eos": True}
    t = time.monotonic()
    response = json.loads(request("/v1/chat/completions", body))
    elapsed = time.monotonic() - t
    assert response["choices"][0]["message"]["content"].strip(), "Empty generated response"
    assert response["usage"]["completion_tokens"] > 0
    return {"id": i, "latency_seconds": elapsed, "prompt_tokens": response["usage"]["prompt_tokens"],
            "completion_tokens": response["usage"]["completion_tokens"],
            "sample": response["choices"][0]["message"]["content"][:150]}


def main():
    deadline = time.monotonic() + 600
    while True:
        try:
            request("/health", timeout=5)
            break
        except Exception:
            if time.monotonic() >= deadline:
                raise RuntimeError("vLLM server not healthy within 600s")
            time.sleep(3)
    models = json.loads(request("/v1/models"))
    assert MODEL in [m["id"] for m in models["data"]]
    first = complete(0)
    hits_before = metric("vllm:prefix_cache_hits")
    queries_before = metric("vllm:prefix_cache_queries")
    running_peak, cache_peak = 0, 0
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        work = [pool.submit(complete, i) for i in range(1, 5)]
        while not all(f.done() for f in work):
            running_peak = max(running_peak, metric("vllm:num_requests_running"))
            cache_peak = max(cache_peak, metric("vllm:kv_cache_usage_perc"))
            time.sleep(0.2)
        outputs = [f.result() for f in work]
    elapsed = time.monotonic() - start
    # Read server counters after all requests finish, not inferred from client-side timing.
    hits = metric("vllm:prefix_cache_hits") - hits_before
    queried = metric("vllm:prefix_cache_queries") - queries_before
    assert running_peak >= 2, f"No scheduler concurrency observed: {running_peak}"
    assert cache_peak > 0, "No KV cache usage observed"
    assert 0 < hits <= queried, f"No verified prefix cache reuse: {hits}/{queried}"
    report = {"status": "PASS", "model": MODEL, "device": "cpu", "requests_succeeded": 5,
              "concurrent_requests_succeeded": len(outputs), "peak_running_requests": running_peak,
              "prefix_cache_hit_tokens": hits, "prefix_cache_queried_tokens": queried,
              "prefix_cache_hit_percent": 100 * hits / queried, "peak_kv_cache_usage_fraction": cache_peak,
              "concurrent_output_tokens_per_second": sum(x["completion_tokens"] for x in outputs) / elapsed,
              "warmup": first, "concurrent": outputs,
              "scope": "CPU serving and observed batching/cache reuse; not GPU throughput or SQL accuracy."}
    print("VLLM_LAB_RESULT " + json.dumps(report), flush=True)
    out = Path("model-lab-results")
    out.mkdir(exist_ok=True)
    (out / "vllm.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
