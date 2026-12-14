"""What an error may say, and to whom.

- A public answer names the kind of error and a fixed sentence about it (`public_error`, `describe`). It never
  repeats an exception's own text: a driver or a provider writes that text out of what it was given, which is
  configuration (a database host and user, a cache URL, an account id, a key).
- The one text that does come from a driver is a database's complaint about a statement ("no such column: x"):
  the SQL console and the repair loop need it. `sql_error` lets it through only when it is about the statement and
  not about the connection, and with every value the settings hold masked (`public_text`).
- The server log keeps the whole error, message and traceback, with credentials masked (`redact`, `LogRedaction`).
  Hosts, user names and account ids stay in the log: whoever operates the service needs them.

Not covered: a logger other than `bicopilot` and `uvicorn.error` (one named below `bicopilot`, or a library's own),
text printed outside logging, and Langfuse traces, which carry a failed step's error text as the SDK records it.
The README says the same under Limits.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import unquote, urlsplit

MASK = "***"
WAREHOUSE_UNREACHABLE = "the warehouse could not be reached"

_ERROR_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")

# What a failure of the model path is called in public, by kind. Fixed sentences: nothing from the exception.
_REASONS = {
    "timeout": "the model provider did not answer in time",
    "limited": "the model provider is limiting requests (rate limit or quota)",
    "credentials": "the model provider refused the request's credentials",
    "unreachable": "the model provider could not be reached",
    "provider": "the model provider reported an error",
    "rejected": "the model provider rejected the request",
    "unusable": "the model's answer could not be used",
    "warehouse": "the warehouse could not be queried",
    "failed": "the model call failed",
}

# Credentials, wherever they are written: scheme://user:PASSWORD@host, password=..., Authorization headers, bearer
# tokens, and strings shaped like a provider's key (a provider's own half-masked form of one included).
_URL_PASSWORD = re.compile(r"(?P<head>\b[A-Za-z][A-Za-z0-9+.\-]{0,31}://[^\s/:@]*):[^\s/]+@")
_AUTHORIZATION = re.compile(
    r"(?P<key>\bauthorization\b[\"']?\s*[=:]\s*[\"']?)(?:(?:Bearer|Basic)\s+)?[^\s\"',;]+", re.IGNORECASE
)
_BEARER = re.compile(r"\b(?P<scheme>Bearer)\s+[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE)
_KEYED = re.compile(
    r"(?P<key>(?:password|passwd|pwd|secret|token(?!s)|api[_-]?key|access[_-]?key)[A-Za-z0-9_.\-]{0,40}"
    r"[\"']?\s*[=:]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&)}\]\"']+)",
    re.IGNORECASE,
)
_KEY_SHAPES = re.compile(
    r"\b(?:sk|rk)-[A-Za-z0-9_\-*.]{6,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\brnd_[A-Za-z0-9]{16,}"
    r"|\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"
)
# Not credentials, so a log keeps them; a public answer does not: a provider's account and project ids, a URL that
# names a user, the host and user of a connection string, an IP address.
_ACCOUNT_IDS = re.compile(r"\b(?:org-|proj[-_])[A-Za-z0-9]{8,}\b")
_URL_WITH_USER = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]{0,31}://[^\s/@]*@\S*")
_DSN_PAIRS = re.compile(r"\b(?P<key>host|hostaddr|user|dbname)=[^\s,;]+", re.IGNORECASE)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# A database error that is about reaching or entering the database, not about the statement that was sent.
_NOT_THE_STATEMENT = re.compile(
    r"connection to server|could not connect|connection refused|connection timed out|connection reset|"
    r"could not translate host name|name or service not known|getaddrinfo|no route to host|"
    r"authentication failed|no pg_hba\.conf entry|role \"[^\"]*\" does not exist|"
    r"database \"[^\"]*\" does not exist|ssl (?:connection|syscall|error)|server closed the connection|"
    r"terminating connection|too many (?:connections|clients)|the connection is (?:lost|closed)|"
    r"unable to open database file|\berrno\b",
    re.IGNORECASE,
)

_SECRET_SETTINGS = ("llm_api_key", "milvus_token", "langfuse_secret_key", "admin_token", "secret_salt")
_URL_SETTINGS = ("database_url", "cache_url", "milvus_uri", "llm_base_url", "langfuse_base_url")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_credentials: tuple[str, ...] = ()  # exact values: masked in logs and in answers
_identifiers: tuple[str, ...] = ()  # addresses and account names around them: masked in answers


def public_error(exc: BaseException) -> str:
    """The kind of error, for a public answer: the exception's class name, and only when it looks like one."""
    name = type(exc).__name__
    return name if _ERROR_NAME.fullmatch(name) else "Exception"


def _status(exc: BaseException) -> int | None:
    for holder in (exc, getattr(exc, "response", None)):
        code = getattr(holder, "status_code", None)
        if isinstance(code, int) and not isinstance(code, bool):
            return code
    return None


def _kind(exc: BaseException) -> str:
    name, status = type(exc).__name__.lower(), _status(exc)
    if (type(exc).__module__ or "").split(".")[0] in ("sqlalchemy", "psycopg", "sqlite3") or name == "queryerror":
        return "warehouse"
    if "timeout" in name or isinstance(exc, TimeoutError):
        return "timeout"
    if "ratelimit" in name or status == 429:
        return "limited"
    if "authentication" in name or "permission" in name or status in (401, 403):
        return "credentials"
    if "connect" in name or isinstance(exc, ConnectionError):
        return "unreachable"
    if "internalserver" in name or "unavailable" in name or "overloaded" in name or (status or 0) >= 500:
        return "provider"
    if "badrequest" in name or "notfound" in name or "unprocessable" in name or 400 <= (status or 0) < 500:
        return "rejected"
    if "validation" in name or "parser" in name or "decode" in name or isinstance(exc, ValueError | TypeError):
        return "unusable"
    return "failed"


def describe(exc: BaseException) -> str:
    """A failure of the model path as a public answer may put it: the kind of error, then a fixed sentence about
    that kind ("RateLimitError: the model provider is limiting requests (rate limit or quota)"). Nothing is taken
    from the exception's own text."""
    return f"{public_error(exc)}: {_REASONS[_kind(exc)]}"


def _distinct(value: str) -> bool:
    """Worth masking by value: not a bare lower-case word ("postgres", "copilot"), which ordinary text also uses
    and which masking everywhere would only garble. In a URL or a key=value pair such a word is still masked by
    its position."""
    if value == "change-me":  # the placeholder the settings ship with is not a secret
        return False
    return len(value) >= 12 or (len(value) >= 4 and not (value.isalpha() and value.islower()))


def remember(settings: Any) -> None:
    """Learn from the settings the values that must not be repeated: the credentials (masked in logs and in
    answers) and the addresses and account names around them (masked in answers). Values add up across calls."""
    global _credentials, _identifiers
    credentials, identifiers = set(_credentials), set(_identifiers)
    credentials.update(str(getattr(settings, name, "") or "") for name in _SECRET_SETTINGS)
    identifiers.add(str(getattr(settings, "langfuse_public_key", "") or ""))
    for name in _URL_SETTINGS:
        value = str(getattr(settings, name, "") or "")
        if "://" not in value:
            continue
        try:
            parts = urlsplit(value)
            host, user, password = parts.hostname or "", parts.username or "", parts.password or ""
        except ValueError:
            continue
        credentials.update((password, unquote(password)))
        if host and host not in _LOCAL_HOSTS:
            identifiers.update((value, host))
        identifiers.add(user)
    _credentials = tuple(sorted((v for v in credentials if _distinct(v)), key=len, reverse=True))
    _identifiers = tuple(sorted((v for v in identifiers if _distinct(v)), key=len, reverse=True))


def redact(text: str) -> str:
    """Mask credentials in a text: every credential the settings hold, passwords in URLs and in key=value pairs,
    Authorization headers, bearer tokens and key-shaped strings. This is what a log line goes through."""
    if not text:
        return text
    for value in _credentials:
        text = text.replace(value, MASK)
    text = _URL_PASSWORD.sub(rf"\g<head>:{MASK}@", text)
    text = _AUTHORIZATION.sub(rf"\g<key>{MASK}", text)
    text = _BEARER.sub(rf"\g<scheme> {MASK}", text)
    text = _KEYED.sub(rf"\g<key>{MASK}", text)
    return _KEY_SHAPES.sub(lambda m: m.group(0)[:3] + MASK, text)


def public_text(text: str) -> str:
    """A driver's text made fit for a public answer: credentials masked (`redact`), then every address and account
    name the settings hold, then anything shaped like one (a URL that names a user, the host and user of a
    connection string, an IP address, a provider's account id)."""
    text = redact(text)
    for value in _identifiers:
        text = text.replace(value, MASK)
    text = _URL_WITH_USER.sub(MASK, text)
    text = _DSN_PAIRS.sub(rf"\g<key>={MASK}", text)
    return _ACCOUNT_IDS.sub(MASK, _IPV4.sub(MASK, text))


def sql_error(message: str) -> str:
    """A database's complaint as an answer may show it. One about the statement keeps its first line, with every
    configured value masked; one about the connection (a host, a user, authentication) is replaced whole."""
    line = (str(message).splitlines() or [""])[0].strip()
    if _NOT_THE_STATEMENT.search(line):
        return WAREHOUSE_UNREACHABLE
    return public_text(line) or "the query failed"


class LogRedaction(logging.Filter):
    """Masks credentials in a log record, message and traceback, before any handler sees it.

    The traceback is rendered here, masked, and the exception itself is taken off the record, so no handler can
    format the unmasked one. Formatters print the rendered text as they would have printed their own."""

    _plain = logging.Formatter()

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            try:
                message = record.getMessage()
            except Exception:  # arguments that do not fit the message: the record is still worth writing
                message = str(record.msg)
            record.msg, record.args = redact(message), None
            if record.exc_info:
                if not record.exc_text:
                    record.exc_text = self._plain.formatException(record.exc_info)
                record.exc_info = None
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
            if record.stack_info:
                record.stack_info = redact(record.stack_info)
        except Exception:  # the mask must not break the call that logs, nor let through what it could not mask
            record.msg, record.args = "a log record was withheld: it could not be redacted", None
            record.exc_info = record.exc_text = record.stack_info = None
        return True


_LOG_REDACTION = LogRedaction()


def protect_logs(*names: str) -> None:
    """Put the redaction on the loggers this application's errors are written through: its own, and the server's
    (uvicorn logs an unhandled exception's traceback there)."""
    for name in names or ("bicopilot", "uvicorn.error"):
        logger = logging.getLogger(name)
        if _LOG_REDACTION not in logger.filters:
            logger.addFilter(_LOG_REDACTION)


protect_logs("bicopilot")  # wherever the package is used: the API, the evaluation, the command line
