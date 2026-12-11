"""Token and cost accounting for one question.

Every model call the agents make goes through `OpenAILLM`, which reports the call here. `Copilot.ask` opens a
tracking scope around the graph run, so concurrent questions never mix their counts: the scope lives in a
context variable, and the counter it holds is shared by reference with the threads LangGraph runs nodes on.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Usage:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        with self._lock:
            self.model_calls += 1
            self.input_tokens += int(input_tokens or 0)
            self.output_tokens += int(output_tokens or 0)

    def cost_usd(self, input_per_mtok: float = 0.0, output_per_mtok: float = 0.0) -> float | None:
        """Cost at the configured prices per million tokens. None when no price is configured: an unknown
        cost is not a cost of zero."""
        if not (input_per_mtok or output_per_mtok):
            return None
        return round(self.input_tokens / 1e6 * input_per_mtok + self.output_tokens / 1e6 * output_per_mtok, 6)

    def as_dict(self, input_per_mtok: float = 0.0, output_per_mtok: float = 0.0) -> dict[str, Any]:
        return {
            "model_calls": self.model_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd(input_per_mtok, output_per_mtok),
        }


_current: ContextVar[Usage | None] = ContextVar("bicopilot_usage", default=None)


@contextmanager
def track() -> Iterator[Usage]:
    """Count the model calls made inside this block."""
    usage = Usage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def record(message: Any) -> None:
    """Add one model call. `message` is what the chat model returned; its `usage_metadata` carries the token
    counts (absent on endpoints that do not report usage, which still counts as a call). A call made outside
    a tracking scope is ignored."""
    usage = _current.get()
    if usage is None:
        return
    meta = getattr(message, "usage_metadata", None) or {}
    usage.add(meta.get("input_tokens", 0), meta.get("output_tokens", 0))
