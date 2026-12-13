"""One-off live regression against the merged PR #8; no credentials or writes to the warehouse."""
import json
import math
import time
import uuid
from pathlib import Path
from check_live_queries import request

CASES = {1, 3, 17, 30, 38, 39, 42, 43}


def same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=0.005)
    return a == b


def check(item):
    q = item["question"]
    gold = request("/sql", {"sql": item["gold_sql"], "role": "analyst"})
    t = time.monotonic()
    answer = request("/chat", {"question": q, "role": "analyst", "retain_memory": False, "session_id": str(uuid.uuid4())})
    elapsed = time.monotonic() - t
    assert answer.get("status") == "answered", (q, answer.get("status"))
    assert answer.get("llm") == "openai" and not answer.get("fallback_error"), (q, "not real-model path")
    assert any(e["node"] == "analyst.critic" and "revision_blocked" in e for e in answer.get("trace", [])), (q, "new critic marker missing")
    assert len(answer["attempts"]) == 1, (q, "unexpected SQL repair")
    idx = [answer["columns"].index(c) for c in gold["columns"]]
    actual = [[r[i] for i in idx] for r in answer["rows"]]
    expected = gold["rows"]
    assert len(actual) == len(expected), (q, len(actual), len(expected))
    # Rank ties need not have the same entity ordering. Compare membership and validate monotone rank.
    if item["id"] in (17, 30):
        values = [r[-1] for r in actual]
        assert values == sorted(values, reverse=item["id"] == 17), (q, "ranking order")
        actual = sorted(actual, key=lambda r: str(r[0]))
        expected = sorted(expected, key=lambda r: str(r[0]))
    for a, b in zip(actual, expected):
        assert len(a) == len(b) and all(same(x, y) for x, y in zip(a, b)), (q, a, b)
    assert answer.get("answer"), (q, "empty summary")
    if item["id"] in (1, 3):
        assert f'{expected[0][0]:,.2f}' in answer["answer"], (q, "numeric answer mismatch")
    print(json.dumps({"id": item["id"], "question": q, "rows": len(actual), "llm": answer["llm"], "cached": answer.get("cached", False), "latency_s": round(elapsed, 2), "sql_attempts": len(answer["attempts"]), "status": "PASS", "summary": answer["answer"].split("\n")[0]}, ensure_ascii=False), flush=True)
    return not answer.get("cached", False)


def main():
    health = request("/healthz")
    assert health["ok"] and health["llm"] == "openai" and health["dialect"] == "postgresql", health
    print("LIVE HEALTH:", json.dumps(health), flush=True)
    path = Path(__file__).resolve().parents[1] / "eval" / "questions.jsonl"
    items = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    fresh = sum(check(item) for item in items if item["id"] in CASES)
    assert fresh > 0, "No fresh model calls"
    print(f"PASS: {len(CASES)}/8 live reference-result checks, {fresh} fresh real-model queries.", flush=True)


if __name__ == "__main__":
    main()
