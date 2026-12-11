"""Token and cost accounting: the counter itself, and that it reaches the agents' model calls."""

from __future__ import annotations

from types import SimpleNamespace

from bicopilot import usage
from bicopilot.llm import FakeLLM


def test_usage_adds_calls_tokens_and_cost():
    u = usage.Usage()
    u.add(1200, 300)
    u.add(800, 200)
    assert (u.model_calls, u.input_tokens, u.output_tokens) == (2, 2000, 500)
    assert u.cost_usd() is None  # no price configured: unknown, not zero
    assert u.cost_usd(2.0, 8.0) == 0.008  # 2000 / 1e6 * 2 + 500 / 1e6 * 8
    assert u.as_dict(2.0, 8.0) == {"model_calls": 2, "input_tokens": 2000, "output_tokens": 500, "cost_usd": 0.008}


def test_record_counts_only_inside_a_tracking_scope():
    message = SimpleNamespace(usage_metadata={"input_tokens": 10, "output_tokens": 4})
    usage.record(message)  # outside a scope: ignored, no error
    with usage.track() as used:
        usage.record(message)
        usage.record(SimpleNamespace())  # an endpoint that reports no usage still made a call
    assert (used.model_calls, used.input_tokens, used.output_tokens) == (2, 10, 4)
    with usage.track() as other:
        pass
    assert other.model_calls == 0


class MeteredLLM(FakeLLM):
    """The deterministic model, reporting usage the way OpenAILLM does after every call."""

    name = "openai"

    def structured(self, *args, **kwargs):
        usage.record(SimpleNamespace(usage_metadata={"input_tokens": 100, "output_tokens": 20}))
        return super().structured(*args, **kwargs)

    def react(self, *args, **kwargs):
        usage.record(SimpleNamespace(usage_metadata={"input_tokens": 50, "output_tokens": 5}))
        return super().react(*args, **kwargs)


def _metered(copilot, monkeypatch):
    from bicopilot.agents.graph import build_graph
    from bicopilot.agents.state import Runtime

    llm = MeteredLLM(copilot.semantic)
    rt = Runtime(
        copilot.settings,
        copilot.semantic,
        copilot.retriever,
        llm,
        copilot.engine,
        copilot.dictionary,
        copilot.masked_columns,
    )
    monkeypatch.setattr(copilot, "llm", llm)
    monkeypatch.setattr(copilot, "graph", build_graph(rt))
    monkeypatch.setattr(copilot.settings, "llm_price_input_per_mtok", 2.0)
    monkeypatch.setattr(copilot.settings, "llm_price_output_per_mtok", 8.0)


def test_a_question_reports_and_records_its_model_usage(copilot, monkeypatch):
    _metered(copilot, monkeypatch)
    copilot.cache.clear()
    try:
        r = copilot.ask("average order value by region 2018")
        used = r["usage"]
        assert r["status"] == "answered" and used["model_calls"] > 0 and used["input_tokens"] > 0
        assert used["cost_usd"] == round(used["input_tokens"] / 1e6 * 2 + used["output_tokens"] / 1e6 * 8, 6)
        row = copilot.run(r["id"])
        assert (row["model_calls"], row["input_tokens"], row["output_tokens"], row["cost_usd"]) == (
            used["model_calls"],
            used["input_tokens"],
            used["output_tokens"],
            used["cost_usd"],
        )
        again = copilot.ask("average order value by region 2018")
        assert again["cached"] is True and again["usage"]["model_calls"] == 0  # a cache hit calls no model
        assert copilot.run(again["id"])["model_calls"] == 0
    finally:
        copilot.cache.clear()  # answers labelled with the metered model must not leak into other tests


def test_the_fast_path_costs_two_model_calls(copilot, monkeypatch):
    """A question the semantic layer fully explains reaches the model twice: to interpret the rows and to
    criticise that interpretation. A residual word brings the planner and the SQL agent's model calls back."""
    _metered(copilot, monkeypatch)
    copilot.cache.clear()
    try:
        fast = copilot.ask("revenue by region 2017")
        full = copilot.ask("top 5 categories by revenue excluding SP 2018")
        assert fast["status"] == full["status"] == "answered"
        assert fast["usage"]["model_calls"] == 2
        assert full["usage"]["model_calls"] > 2
    finally:
        copilot.cache.clear()
