"""Optional tracing: off without keys; when on it sees every agent step of a question, and the reader finds
those steps again in what was exported."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from langchain_core.callbacks import BaseCallbackHandler

from bicopilot import tracing
from bicopilot.config import Settings
from bicopilot.tracing import (
    LangfuseReader,
    LangfuseTracer,
    Tracer,
    make_tracer,
    missing_steps,
    read_session,
    summarise_observations,
)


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


def _as_observations(spans) -> list[dict]:
    """Exported spans in the shape Langfuse's observations endpoint returns them."""
    rows = []
    for span in spans:
        attrs = dict(span.attributes or {})
        rows.append(
            {
                "id": f"{span.context.span_id:016x}",
                "traceId": f"{span.context.trace_id:032x}",
                "parentObservationId": f"{span.parent.span_id:016x}" if span.parent else None,
                "name": span.name,
                "type": str(attrs.get("langfuse.observation.type") or "span").upper(),
                "sessionId": attrs.get("session.id"),
                "environment": attrs.get("langfuse.environment"),
                "traceName": attrs.get("langfuse.trace.name"),
                "tags": list(attrs.get("langfuse.trace.tags") or []),
                "usageDetails": {},
            }
        )
    return rows


def _serve(observations: list[dict], page: int = 7) -> ThreadingHTTPServer:
    """A stand-in for the two Langfuse endpoints the reader uses, with pages small enough to need the cursor."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlparse(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            if not self.headers.get("Authorization", "").startswith("Basic "):
                body, code = {"message": "Unauthorized"}, 401
            elif url.path == "/api/public/health":
                body, code = {"status": "OK", "version": "test"}, 200
            else:
                rows = [
                    o
                    for o in observations
                    if query.get("traceId", o["traceId"]) == o["traceId"]
                    and query.get("sessionId", o["sessionId"]) == o["sessionId"]
                ]
                start = int(query.get("cursor", 0))
                meta = {"cursor": str(start + page)} if start + page < len(rows) else {}
                body, code = {"data": rows[start : start + page], "meta": meta}, 200
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_langfuse_tracer_attaches_its_handler_to_a_question(copilot, monkeypatch):
    """With the `trace` extra installed: the real Langfuse handler traces a question. The spans are kept in
    memory instead of being sent, then read the way deploy/langfuse/check.py reads them from a server: every
    step the copilot recorded has an observation in the trace."""
    pytest.importorskip("langfuse")
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    settings = Settings(
        _env_file=None,
        langfuse_public_key="pk-lf-test",
        langfuse_secret_key="sk-lf-test",
        langfuse_base_url="http://127.0.0.1:9",
        langfuse_environment="test",
    )
    tracer = LangfuseTracer(settings, span_exporter=exporter)
    config = tracer.run_config(session_id="s1", tags=["role:analyst"])
    assert config["metadata"] == {
        "langfuse_trace_name": "bi-copilot",
        "langfuse_tags": ["role:analyst"],
        "langfuse_session_id": "s1",
    }
    assert isinstance(config["callbacks"][0], BaseCallbackHandler)
    assert tracer.trace_id(config) is None  # nothing has run through this handler yet

    original = copilot.tracer
    copilot.tracer = tracer
    copilot.cache.clear()
    try:
        r = copilot.ask("freight ratio by region 2017", session_id="s1")
        tracer.flush()
    finally:
        copilot.tracer = original
        copilot.cache.clear()
    assert r["status"] == "answered" and isinstance(r["trace_id"], str)
    steps = [event["node"] for event in r["trace"]]
    assert {"router", "sql.write", "analyst.critic", "respond"} <= set(steps)

    server = _serve(_as_observations(exporter.get_finished_spans()))
    try:
        reader = LangfuseReader(f"http://127.0.0.1:{server.server_address[1]}", "pk-lf-test", "sk-lf-test")
        assert reader.health() == {"status": "OK", "version": "test"}
        observations = reader.observations(trace_id=r["trace_id"])
        assert len(observations) > 7 and reader.observations(trace_id="0" * 32) == []  # more than one page
        assert missing_steps(steps, observations) == [] and missing_steps(["sql.nowhere"], observations) == [
            "sql.nowhere"
        ]
        root = [o for o in observations if not o["parentObservationId"]]
        assert len(root) == 1 and root[0]["traceName"] == "bi-copilot"
        assert set(root[0]["tags"]) == {"role:analyst", "llm:fake"}
        assert {o["sessionId"] for o in observations} == {"s1"} and {o["environment"] for o in observations} == {"test"}
        session = read_session(reader, "s1", traces=1, timeout=5, pause=0.01)
        assert summarise_observations(session) | {"observations": 0} == {
            "traces": 1,
            "observations": 0,
            "model_calls": 0,  # the deterministic model makes no model call
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": None,
            "models": [],
        }
    finally:
        server.shutdown()

    # The factory builds the same tracer from the keys alone (export disabled here, so nothing is sent). It
    # comes after the traced question: the SDK keeps one client per public key.
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    assert make_tracer(settings.model_copy(update={"langfuse_public_key": "pk-lf-other"})).name == "langfuse"

    # Token totals: the callback moves cached and reasoning tokens to their own keys, and a priority tier
    # repeats tokens that are already counted. A cost is reported only when every call has one.
    calls = [
        {"traceId": "a", "type": "GENERATION", "model": "m", "totalCost": 0.5}
        | {"usageDetails": {"input": 976, "input_cache_read": 1024, "input_priority": 2000, "output": 200}},
        {"traceId": "b", "type": "generation", "model": "m", "totalCost": 0.25}
        | {"usageDetails": {"input": 10, "output": 5, "output_reasoning": 300, "total": 315}},
        {"traceId": "b", "type": "CHAIN"},
    ]
    assert summarise_observations(calls) == {
        "traces": 2,
        "observations": 3,
        "model_calls": 2,
        "input_tokens": 2010,
        "output_tokens": 505,
        "cost_usd": 0.75,
        "models": ["m"],
    }
    assert summarise_observations(calls[:1] + [calls[1] | {"totalCost": None}])["cost_usd"] is None
