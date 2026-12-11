"""Optional tracing with Langfuse.

Off by default. With LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY set and the `trace` extra installed
(`pip install -e ".[trace]"`), every question becomes one Langfuse trace: the LangGraph nodes as spans and each
model call as a generation with its prompt, output, token counts and latency. Langfuse is attached as a
LangChain callback on the graph run, so the agents do not know it exists and the zero-infra path never imports it.

What leaves the process when tracing is on: the question, the prompts (which include the result rows shown to
the analyst agent) and the answers. The demo data is the public Olist dataset; think before pointing this at
anything private.
"""

from __future__ import annotations

import logging
from typing import Any

from .config import Settings

log = logging.getLogger("bicopilot")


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

    def __init__(self, settings: Settings):
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        self._client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            base_url=settings.langfuse_base_url or None,
            environment=settings.langfuse_environment or None,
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
