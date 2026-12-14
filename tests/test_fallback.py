import json
import logging

from bicopilot.llm import LLM


class RateLimitError(Exception):
    """Shaped like a provider's error: a status code, and a message made of the account's own details."""

    status_code = 429


class ExplodingLLM(LLM):
    name = "openai"  # pretend to be the model path

    def __init__(self, message: str):
        self.message = message

    def structured(self, *a, **k):
        raise RateLimitError(self.message)

    def react(self, *a, **k):
        raise RateLimitError(self.message)


def test_model_failure_degrades_to_deterministic_answer(copilot, monkeypatch, caplog, fictitious):
    from bicopilot.agents.graph import build_graph
    from bicopilot.agents.sql_agent import build_sql_agent
    from bicopilot.agents.state import Runtime
    from bicopilot.llm import FakeLLM
    from bicopilot.semantic import Plan

    said = f"{fictitious.provider_message} (while using {fictitious.database_message})"
    limited = "RateLimitError: the model provider is limiting requests (rate limit or quota)"
    exploding = ExplodingLLM(said)
    rt = Runtime(copilot.settings, copilot.semantic, copilot.retriever, exploding, copilot.engine)
    monkeypatch.setattr(copilot, "llm", exploding)
    monkeypatch.setattr(copilot, "graph", build_graph(rt))
    fallback_rt = Runtime(
        copilot.settings, copilot.semantic, copilot.retriever, FakeLLM(copilot.semantic), copilot.engine
    )
    monkeypatch.setattr(copilot, "fallback_graph", build_graph(fallback_rt))
    copilot.cache.clear()
    with caplog.at_level(logging.WARNING, logger="bicopilot"):
        r = copilot.ask("revenue by region 2017")
    assert r["status"] == "answered" and r["row_count"] == 5
    # The fallback is still announced: the label, the note in the answer, and a reason a visitor can read.
    assert r["llm"] == "fake (fallback)" and "deterministic compiler answered" in r["answer"]
    assert r["fallback_error"] == limited
    # Nothing of the provider's own message is in the answer: no key, no account id, no address.
    assert not fictitious.found(json.dumps(r, default=str))
    # The log has the whole error for whoever runs the service, with the credentials in it masked.
    assert "model path failed" in caplog.text and "Traceback" in caplog.text
    assert fictitious.account in caplog.text and fictitious.host in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)
    assert copilot.ask("revenue by region 2017")["cached"] is False  # degraded answers are not cached

    # An exploration that fails while the rest of the model path works is traced as skipped, by kind: the trace
    # is part of the answer.
    class ExploringFails(FakeLLM):
        def react(self, *a, **k):
            raise RateLimitError(said)

    exploring = Runtime(
        copilot.settings, copilot.semantic, copilot.retriever, ExploringFails(copilot.semantic), copilot.engine
    )
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="bicopilot"):
        out = build_sql_agent(exploring).invoke(
            {
                "question": "revenue by region",
                "as_of": copilot.as_of,
                "plan": Plan(metrics=["revenue"], dimensions=["region"]).model_dump(),
            }
        )
    explored = next(e for e in out["trace"] if e["node"] == "sql.explore")
    assert explored["skipped"] == limited and out["row_count"] == 5 and not out.get("exec_error")
    assert not fictitious.found(json.dumps(out, default=str))
    assert "exploration skipped" in caplog.text and fictitious.account in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)
