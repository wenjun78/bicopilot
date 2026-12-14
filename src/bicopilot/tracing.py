"""Optional tracing with Langfuse.

Off by default. With LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY set and the `trace` extra installed
(`pip install -e ".[trace]"`), every question becomes one Langfuse trace: the LangGraph nodes as spans and each
model call as a generation with its prompt, output, token counts and latency. Langfuse is attached as a
LangChain callback on the graph run, so the agents do not know it exists and the zero-infra path never imports it.

What leaves the process when tracing is on: the question, the prompts (which include the result rows shown to
the analyst agent) and the answers, and for a step that fails the error's own text, which the SDK records as the
observation's status message. The masks in disclosure.py do not apply to any of it. The demo data is the public
Olist dataset; think before pointing this at anything private.

`LangfuseReader` goes the other way: it reads a project's observations back through Langfuse's public API, so a
script can prove that what the copilot did is what arrived (deploy/langfuse/check.py, eval/llm_eval.py). It uses
the standard library only.
"""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping
from typing import Any

from .config import Settings

log = logging.getLogger("bicopilot")

LANGFUSE_CLOUD = "https://cloud.langfuse.com"  # where the SDK sends traces when no base URL is set
# Field groups of GET /api/public/v2/observations that a check or a report needs.
OBSERVATION_FIELDS = "core,basic,model,usage,metrics,trace_context"


class Tracer:
    """No tracing: the default, and what every caller gets when Langfuse is not configured."""

    name = "none"

    def run_config(self, *, session_id: str = "", tags: list[str] | None = None) -> dict[str, Any]:
        """Extra keys for the graph's RunnableConfig (callbacks and trace attributes)."""
        return {}

    def trace_id(self, run_config: dict[str, Any]) -> str | None:
        """Id of the trace a finished run produced, so a recorded run can be found in the tracing UI."""
        return None

    def flush(self) -> None:
        """Send what is buffered. Scripts call this before they exit; a server flushes in the background."""
        return None


class LangfuseTracer(Tracer):
    name = "langfuse"

    def __init__(self, settings: Settings, span_exporter: Any = None):
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        extra = {"span_exporter": span_exporter} if span_exporter is not None else {}  # tests keep spans in memory
        self._client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            base_url=settings.langfuse_base_url or None,
            environment=settings.langfuse_environment or None,
            **extra,
        )
        self._handler_cls = CallbackHandler
        self._public_key = settings.langfuse_public_key
        self._trace_name = settings.agent_name

    def run_config(self, *, session_id: str = "", tags: list[str] | None = None) -> dict[str, Any]:
        # A handler per question: it remembers the id of the trace it wrote, which concurrent questions
        # sharing one handler would overwrite.
        handler = self._handler_cls(public_key=self._public_key)
        metadata: dict[str, Any] = {"langfuse_trace_name": self._trace_name, "langfuse_tags": list(tags or [])}
        if session_id:
            metadata["langfuse_session_id"] = session_id[:200]
        return {"callbacks": [handler], "metadata": metadata}

    def trace_id(self, run_config: dict[str, Any]) -> str | None:
        for handler in run_config.get("callbacks", []):
            found = getattr(handler, "last_trace_id", None)
            if found:
                return str(found)
        return None

    def flush(self) -> None:
        try:
            self._client.flush()
        except Exception:  # a tracing problem must never surface as a failed answer or a failed script
            log.exception("Langfuse flush failed")


def make_tracer(settings: Settings) -> Tracer:
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return Tracer()
    try:
        return LangfuseTracer(settings)
    except ImportError:
        log.warning(
            "Langfuse keys are set but the langfuse package is missing; install the `trace` extra. Tracing is off."
        )
    except Exception:  # a tracing problem must never stop the copilot from answering
        log.exception("Langfuse could not be initialised; tracing is off")
    return Tracer()


def observation_name(step: str) -> str:
    """The name Langfuse shows for one step of the copilot's own trace: `sql.write` is the `write` node of the
    SQL agent, `router` is `router`."""
    return step.rsplit(".", 1)[-1]


def missing_steps(steps: Iterable[str], observations: Iterable[Mapping[str, Any]]) -> list[str]:
    """Steps of the copilot's own trace that have no observation of the same name in the Langfuse trace."""
    names = {str(o.get("name") or "") for o in observations}
    return [step for step in steps if observation_name(step) not in names]


class LangfuseReader:
    """Reads observations back from a Langfuse project (public API, basic auth with the project's keys)."""

    def __init__(self, base_url: str, public_key: str, secret_key: str, timeout: float = 20.0):
        self.base_url = (base_url or LANGFUSE_CLOUD).rstrip("/")
        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
        self._timeout = timeout

    @classmethod
    def from_settings(cls, settings: Settings, timeout: float = 20.0) -> LangfuseReader:
        return cls(settings.langfuse_base_url, settings.langfuse_public_key, settings.langfuse_secret_key, timeout)

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})
        request = urllib.request.Request(f"{self.base_url}{path}{'?' + query if query else ''}", headers=self._headers)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:  # say what the server said, not only the status line
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise OSError(f"Langfuse answered {exc.code} for {path}: {detail}") from exc

    def health(self) -> dict[str, Any]:
        """`{"status": "OK", "version": "..."}` once the server is up."""
        return self._get("/api/public/health")

    def observations(
        self, *, trace_id: str = "", session_id: str = "", fields: str = OBSERVATION_FIELDS, max_pages: int = 50
    ) -> list[dict[str, Any]]:
        """Every observation of one trace or one session. The endpoint pages with a cursor; a page may be
        short or empty while more follow, so the cursor decides when to stop."""
        found: list[dict[str, Any]] = []
        cursor = ""
        for _ in range(max_pages):
            page = self._get(
                "/api/public/v2/observations",
                {"traceId": trace_id, "sessionId": session_id, "fields": fields, "limit": 1000, "cursor": cursor},
            )
            found.extend(page.get("data") or [])
            cursor = (page.get("meta") or {}).get("cursor") or ""
            if not cursor:
                break
        return found


def read_session(
    reader: LangfuseReader,
    session_id: str,
    *,
    traces: int,
    model_calls: int = 0,
    timeout: float = 120.0,
    pause: float = 3.0,
) -> list[dict[str, Any]]:
    """The observations of one session. Ingestion is asynchronous, so this polls until Langfuse holds at least
    the expected traces and model calls and two reads in a row return the same number of observations; when
    the time is up it returns what is there."""
    deadline = time.monotonic() + timeout
    previous = -1
    while True:
        observations = reader.observations(session_id=session_id)
        totals = summarise_observations(observations)
        arrived = totals["traces"] >= traces and totals["model_calls"] >= model_calls
        if (arrived and len(observations) == previous) or time.monotonic() >= deadline:
            return observations
        previous = len(observations)
        time.sleep(pause)


def _tokens(usage: Mapping[str, Any], kind: str) -> int:
    """Tokens of one kind (`input` or `output`) as the model counted them. The Langfuse callback files cached
    and reasoning tokens under their own keys (`input_cache_read`, `output_reasoning`) and takes them out of
    `input` and `output`, so a kind's total is the sum over its keys. Priority-tier keys repeat tokens that
    are already counted and are left out."""
    return sum(
        int(value or 0)
        for key, value in usage.items()
        if key == kind or (key.startswith(f"{kind}_") and not key.startswith(f"{kind}_priority"))
    )


def summarise_observations(observations: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What a set of observations adds up to: traces, observations, and the model calls with the tokens and
    the cost Langfuse attached to them. The cost is None unless Langfuse priced every call: a model it has no
    price for would otherwise read as a cheaper run."""
    rows = list(observations)
    calls = [o for o in rows if str(o.get("type") or "").upper() == "GENERATION"]
    costs = [float(o.get("totalCost") or 0) for o in calls]
    return {
        "traces": len({o.get("traceId") for o in rows if o.get("traceId")}),
        "observations": len(rows),
        "model_calls": len(calls),
        "input_tokens": sum(_tokens(o.get("usageDetails") or {}, "input") for o in calls),
        "output_tokens": sum(_tokens(o.get("usageDetails") or {}, "output") for o in calls),
        "cost_usd": round(sum(costs), 6) if costs and all(cost > 0 for cost in costs) else None,
        "models": sorted({str(o["model"]) for o in calls if o.get("model")}),
    }
