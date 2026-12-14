"""Viewer masking, the SQL console, exports, attachments, the fast path and the "how it was calculated" detail."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from bicopilot import disclosure
from bicopilot.access import Policy, rewrite_sql
from bicopilot.attachments import MAX_BYTES, AttachmentError, extract
from bicopilot.db import QueryError, run_query


def test_rewrite_sql_accepts_sqlalchemy_dialect_names():
    """SQLAlchemy reports 'postgresql'; sqlglot wants 'postgres'. The live service hit this on every viewer question."""
    policy = Policy(role="viewer", masked={"dim_customer.customer_unique_id", "fact_reviews.comment_message"})
    sql = "SELECT c.customer_unique_id, c.customer_state FROM dim_customer AS c LIMIT 5"
    for dialect in ("postgresql", "sqlite", "postgres"):
        out, hits = rewrite_sql(sql, policy, dialect)
        assert hits == ["customer_unique_id"] and "'***'" in out and "customer_state" in out


def test_viewer_answers_are_masked_and_carry_no_workings(copilot):
    copilot.cache.clear()
    r = copilot.ask("late delivery rate by region 2018", session_id="viewer-1", role="viewer")
    assert r["status"] == "answered" and r["role"] == "viewer"
    assert r["trace"] == [] and r["tool_steps"] == [] and r["retrieval"] is None
    a = copilot.ask("late delivery rate by region 2018", session_id="analyst-1", role="analyst")
    assert a["trace"] and a["retrieval"] is not None


def test_fast_path_skips_exploration_and_model_write_when_the_layer_is_confident(copilot):
    copilot.cache.clear()
    r = copilot.ask("top 5 categories by revenue last quarter", session_id="fast")
    by_node = {e["node"]: e for e in r["trace"]}
    assert by_node["planner.resolve"]["fast_path"] is True and by_node["planner.resolve"]["unexplained"] == []
    assert by_node["sql.explore"].get("skipped") == "confident resolution"
    assert "confident" in by_node["sql.write"]["rationale"]
    assert r["status"] == "answered" and r["row_count"] == 5

    r2 = copilot.ask("how many orders did customers from SP place in 2017", session_id="slow")
    resolve = next(e for e in r2["trace"] if e["node"] == "planner.resolve")
    assert resolve["fast_path"] is False and "place" in resolve["unexplained"]


def test_method_detail_explains_the_calculation(copilot):
    copilot.cache.clear()
    r = copilot.ask("late delivery rate", session_id="method")
    m = r["method"]
    assert m["metrics"][0]["id"] == "late_delivery_rate" and "NULLIF" in m["metrics"][0]["formula"]
    assert m["period"] == "all dates in the data" and m["grouping"] == []
    assert m["sentence"].startswith("Share of delivered orders")
    r2 = copilot.ask("revenue by region 2017", session_id="method2")
    assert r2["method"]["period"].startswith("2017") and r2["method"]["grouping"] == ["region"]


def test_console_runs_guarded_sql_and_masks_for_viewers(client, open_client, settings, monkeypatch, caplog, fictitious):
    body = {"sql": "SELECT customer_unique_id, customer_state FROM dim_customer LIMIT 3", "role": "analyst"}
    r = client.post("/sql", json=body).json()
    assert r["row_count"] == 3 and r["columns"] == ["customer_unique_id", "customer_state"]
    assert len(r["rows"][0][0]) == 32
    v = client.post("/sql", json={**body, "role": "viewer"}).json()
    assert v["rows"][0][0] == "***" and "customer_unique_id" in v["masked_columns"]
    bad = client.post("/sql", json={"sql": "DELETE FROM dim_customer", "role": "analyst"})
    assert bad.status_code == 400

    # A statement's own mistake is still explained, in the guard's words or the database's.
    assert bad.json()["detail"].startswith("rejected by the guard: only SELECT is allowed")
    wrong = open_client.post("/sql", json={"sql": "SELECT no_such_column FROM dim_customer", "role": "analyst"})
    assert wrong.status_code == 400 and wrong.json()["detail"].startswith("query failed: ")
    assert "no_such_column" in wrong.json()["detail"]

    # What a database says about the connection never reaches an answer: run_query replaces it whole, and the
    # log keeps it with the credentials masked.
    class Refusing:  # stands in for an engine whose connection fails while the statement is sent
        dialect = SimpleNamespace(name="postgresql")

        def connect(self):
            return self

        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception(fictitious.database_message))

        def close(self):
            pass

    with caplog.at_level(logging.WARNING, logger="bicopilot"), pytest.raises(QueryError) as refused:
        run_query(Refusing(), "SELECT 1", 10, 5)
    assert str(refused.value) == "the warehouse could not be reached"
    assert "a query error was reworded" in caplog.text and fictitious.host in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)

    # The rules behind that, on made-up values. A log line keeps addresses and account ids and loses credentials;
    # a public text loses both, the configured ones by value and the rest by shape.
    monkeypatch.setattr(disclosure, "_credentials", ())
    monkeypatch.setattr(disclosure, "_identifiers", ())
    everything = f"{fictitious.database_message}; {fictitious.provider_message}; password={fictitious.password}"
    logged = disclosure.redact(everything)
    assert not fictitious.found(logged, fictitious.credentials)
    assert {fictitious.host, fictitious.user, fictitious.address, fictitious.account} <= set(fictitious.found(logged))
    disclosure.remember(fictitious.settings(settings))
    assert not fictitious.found(disclosure.public_text(everything))
    assert disclosure.sql_error('column "no_such_column" does not exist\nLINE 1: ...') == (
        'column "no_such_column" does not exist'
    )
    assert disclosure.sql_error(f"permission denied for schema {fictitious.user}") == "permission denied for schema ***"
    assert disclosure.sql_error(fictitious.database_message) == "the warehouse could not be reached"
    assert disclosure.redact(f"key {fictitious.api_key}") == "key ***"  # a configured credential, by value
    for name in ("bicopilot", "uvicorn.error"):  # the application's own logger and the server's
        assert any(isinstance(f, disclosure.LogRedaction) for f in logging.getLogger(name).filters), name
    # If the mask itself fails, the record is withheld, not written unmasked.
    monkeypatch.setattr(disclosure, "redact", lambda _text: 1 / 0)
    caplog.clear()
    logging.getLogger("bicopilot").error("carrying %s", fictitious.password)
    assert "a log record was withheld" in caplog.text and fictitious.password not in caplog.text


def test_export_dictionary_and_attachments(client, open_client, monkeypatch, caplog, fictitious):
    r = client.post(
        "/export",
        json={"columns": ["region", "revenue"], "rows": [["South", 1.5], ["North", 2]], "format": "csv", "title": "t"},
    )
    assert r.status_code == 200 and "region,revenue" in r.text and "South" in r.text
    d = client.get("/dictionary", params={"role": "viewer"}).json()
    names = {t["name"] for t in d["tables"]}
    assert {"fact_orders", "dim_customer"} <= names
    cust = next(t for t in d["tables"] if t["name"] == "dim_customer")
    col = next(c for c in cust["columns"] if c["name"] == "customer_unique_id")
    assert col["masked_for_viewer"] is True and d["relationships"]

    # Attachments. The module's own sentences reach the visitor as they are; a parser's or a provider's do not.
    text = open_client.post("/attachments", files={"file": ("notes.txt", b"revenue was 12", "text/plain")})
    assert text.status_code == 200 and text.json()["text"] == "revenue was 12"
    odd = open_client.post("/attachments", files={"file": ("model.bin", b"\x00\x01", "application/octet-stream")})
    assert odd.status_code == 400 and odd.json()["detail"] == "unsupported attachment type application/octet-stream"
    with pytest.raises(AttachmentError, match="file is larger than 8 MB"):
        extract("big.txt", "text/plain", b"x" * (MAX_BYTES + 1))

    def broken_pdf(_name, _data):
        raise RuntimeError(f"cannot parse; cache at {fictitious.cache_url}; {fictitious.provider_message}")

    monkeypatch.setattr("bicopilot.attachments._pdf", broken_pdf)
    with caplog.at_level(logging.WARNING, logger="bicopilot"):
        unread = open_client.post("/attachments", files={"file": ("report.pdf", b"%PDF-1.4", "application/pdf")})
    assert unread.status_code == 400 and unread.json() == {"detail": "the file could not be read: RuntimeError"}
    assert not fictitious.found(unread.text)
    assert "attachment could not be read" in caplog.text and fictitious.cache_host in caplog.text

    class Vision:  # a model whose image call fails the way a provider's does
        name = "openai"

        class client:  # the attribute the module calls
            @staticmethod
            def invoke(_messages):
                raise TimeoutError(fictitious.provider_message)

    note = extract("chart.png", "image/png", b"\x89PNG", llm=Vision()).note
    assert note == "image could not be read: TimeoutError"
    assert "image could not be read" in caplog.text and fictitious.account in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)
