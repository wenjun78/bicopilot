"""Optional tracing: off without keys, and when on it sees every agent step of a question."""

from __future__ import annotations

import pytest
from langchain_core.callbacks import BaseCallbackHandler

from bicopilot import tracing
from bicopilot.config import Settings
from bicopilot.tracing import Tracer, make_tracer


def test_tracing_is_off_without_keys():
    tracer = make_tracer(Settings(_env_file=None))
    assert tracer.name == "none"
    assert tracer.run_config(session_id="s", tags=["t"]) == {} and tracer.trace_id({}) is None
    tracer.flush()  # nothing to send, nothing raised


def test_healthz_reports_the_tracer(client):
    assert client.get("/healthz").json()["tracing"] == "none"


class Recorder(BaseCallbackHandler):
    def __init__(self):
        self.steps: list[str] = []
        self.metadata: dict = {}

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):
        self.steps.append(kwargs.get("name") or (serialized or {}).get("name") or "")
        self.metadata.update(metadata or {})


class RecordingTracer(Tracer):
    name = "recording"

    def __init__(self):
        self.handler = Recorder()

    def run_config(self, *, session_id="", tags=None):
        return {
            "callbacks": [self.handler],
            "metadata": {"langfuse_session_id": session_id, "langfuse_tags": list(tags or [])},
        }

    def trace_id(self, run_config):
        return "trace-123" if run_config.get("callbacks") else None


def test_the_tracer_sees_every_agent_step_of_a_question(copilot, monkeypatch):
    tracer = RecordingTracer()
    monkeypatch.setattr(copilot, "tracer", tracer)
    copilot.cache.clear()
    r = copilot.ask("freight by region 2018", session_id="sess-1", role="viewer")
    assert r["status"] == "answered" and r["trace_id"] == "trace-123"
    assert {"router", "planner_agent", "sql_agent", "analyst_agent", "respond"} <= set(tracer.handler.steps)
    assert tracer.handler.metadata["langfuse_session_id"] == "sess-1"
    assert {"role:viewer", "llm:fake"} <= set(tracer.handler.metadata["langfuse_tags"])
    assert copilot.run(r["id"])["trace_id"] == "trace-123"
    copilot.cache.clear()


def test_a_missing_package_or_a_bad_setup_turns_tracing_off(monkeypatch):
    settings = Settings(_env_file=None, langfuse_public_key="pk-lf-test", langfuse_secret_key="sk-lf-test")

    def missing(self, settings):
        raise ImportError("No module named 'langfuse'")

    monkeypatch.setattr(tracing.LangfuseTracer, "__init__", missing)
    assert make_tracer(settings).name == "none"

    def broken(self, settings):
        raise RuntimeError("bad host")

    monkeypatch.setattr(tracing.LangfuseTracer, "__init__", broken)
    assert make_tracer(settings).name == "none"


def test_langfuse_tracer_attaches_its_handler_to_a_question(copilot, monkeypatch):
    """With the `trace` extra installed: build the real Langfuse handler (export disabled, so no network) and
    answer a question through it."""
    pytest.importorskip("langfuse")
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    tracer = make_tracer(
        Settings(
            _env_file=None,
            langfuse_public_key="pk-lf-test",
            langfuse_secret_key="sk-lf-test",
            langfuse_base_url="http://127.0.0.1:9",
            langfuse_environment="test",
        )
    )
    assert tracer.name == "langfuse"
    config = tracer.run_config(session_id="s1", tags=["role:analyst"])
    assert config["metadata"] == {
        "langfuse_trace_name": "bi-copilot",
        "langfuse_tags": ["role:analyst"],
        "langfuse_session_id": "s1",
    }
    assert isinstance(config["callbacks"][0], BaseCallbackHandler)
    assert tracer.trace_id(config) is None  # nothing has run through this handler yet

    monkeypatch.setattr(copilot, "tracer", tracer)
    copilot.cache.clear()
    r = copilot.ask("freight ratio by region 2017", session_id="s1")
    assert r["status"] == "answered" and (r["trace_id"] is None or isinstance(r["trace_id"], str))
    tracer.flush()
    copilot.cache.clear()
