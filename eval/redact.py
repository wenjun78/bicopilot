"""Take credentials out of files before they are committed.

The LLM evaluation workflow pushes its report and run log to a branch of a public repository. A model client
can echo a key in an error message, so every file goes through this first: the values of the configured
secrets are replaced by their variable names, and anything shaped like an API key or a bearer token is removed.

    python eval/redact.py eval/llm_report.md eval/llm_report.json eval/llm_eval.log
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

# Variables whose values must never reach a committed file.
SECRET_VARIABLES = ("LLM_API_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_PUBLIC_KEY", "DATABASE_URL", "CACHE_URL")
# A shorter value is not a credential, and replacing it would shred ordinary text.
MIN_SECRET_LENGTH = 12
# sk-..., sk-proj-..., sk-lf-..., pk-lf-..., and the masked form clients print (sk-proj-****abcd).
KEY_SHAPED = re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_*-]{8,}")
BEARER = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=-]{16,}")


def redact(text: str, env: Mapping[str, str] | None = None) -> str:
    """`text` without the secrets in `env` (the process environment by default) or anything key-shaped."""
    env = os.environ if env is None else env
    for name in SECRET_VARIABLES:
        value = (env.get(name) or "").strip()
        if len(value) >= MIN_SECRET_LENGTH:
            text = text.replace(value, f"[{name}]")
    text = KEY_SHAPED.sub("[redacted key]", text)
    return BEARER.sub(r"\1 [redacted]", text)


def main(argv: list[str] | None = None) -> int:
    paths = [Path(p) for p in (sys.argv[1:] if argv is None else argv)]
    if not paths:
        print("usage: python eval/redact.py FILE [FILE ...]", file=sys.stderr)
        return 2
    for path in paths:
        before = path.read_text(encoding="utf-8", errors="replace")
        after = redact(before)
        if after != before:
            path.write_text(after, encoding="utf-8")
        print(f"{path}: {'redacted' if after != before else 'clean'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
