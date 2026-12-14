import logging
import time
import uuid

from fastapi.testclient import TestClient

from bicopilot.api import create_app, public_error


def test_healthz_and_catalog(client, settings, monkeypatch, caplog, fictitious):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    h = client.get("/healthz").json()
    assert h["ok"] and h["llm"] == "fake"
    # The deployed revision. Every key the endpoint had is still there and `commit` is the only new one:
    # a key added here is public, so adding one has to be a decision, not a side effect.
    assert set(h) == {"ok", "as_of", "llm", "vector_backend", "reranker", "cache", "dialect", "tracing", "commit"}
    assert h["commit"] is None  # not on Render: the key is present and null
    sha = "dc6d6233f609f55263c790b5031252a93c91b31a"
    monkeypatch.setenv("RENDER_GIT_COMMIT", sha)
    assert client.get("/healthz").json()["commit"] == sha
    monkeypatch.setenv("RENDER_GIT_COMMIT", f"  {sha[:7].upper()}\n")
    assert client.get("/healthz").json()["commit"] == sha[:7]
    # Only a commit hash is ever repeated; anything else in the variable is ignored.
    for not_a_commit in ("postgresql://user:secret@host/db", "sk-live-0123456789abcdef", "main", "abc12", sha + "0"):
        monkeypatch.setenv("RENDER_GIT_COMMIT", not_a_commit)
        assert client.get("/healthz").json()["commit"] is None, not_a_commit
    assert client.head("/healthz").status_code == 200
    cat = client.get("/catalog").json()
    assert any(m["id"] == "revenue" for m in cat["metrics"]) and cat["rules"]

    # A failed start. What went wrong is worded in configuration (hosts, users, keys, account ids), so the error's
    # text goes to the server log only. /healthz and the 503 of every data endpoint are public: they carry the
    # kind of error and nothing from its message.
    class WarehouseUnreachable(RuntimeError):
        pass

    def fail_to_start(_settings):
        raise WarehouseUnreachable(f"cannot start: {fictitious.database_message}; {fictitious.provider_message}")

    monkeypatch.setattr("bicopilot.api.Copilot", fail_to_start)
    with caplog.at_level(logging.ERROR, logger="bicopilot"), TestClient(create_app(settings)) as failed:
        assert failed.app.debug is False  # a debug server would render tracebacks into its answers
        deadline = time.time() + 30
        while (health := failed.get("/healthz")).json()["status"] != "failed":
            assert time.time() < deadline, "the failed start was never reported"
            time.sleep(0.05)
        assert health.status_code == 503 and health.headers["retry-after"] == "5"
        body = health.json()
        assert set(body) == {"ok", "status", "error", "elapsed_s", "commit"}  # the keys it always had
        assert body["ok"] is False and body["error"] == "WarehouseUnreachable"
        answers = [
            health,
            failed.get("/catalog"),
            failed.get("/dictionary"),
            failed.post("/chat", json={"question": "revenue by state 2017"}),
            failed.post("/sql", json={"sql": "SELECT 1"}),
            failed.post("/sql/explain", json={"columns": ["n"], "rows": [[1]]}),
            failed.post("/export", json={"columns": ["n"], "rows": [[1]]}),
            failed.post("/a2a", json={"jsonrpc": "2.0", "id": "1", "method": "message/send"}),
        ]
        for answer in answers:
            assert answer.status_code == 503, answer.request.url
            assert not fictitious.found(answer.text) and "cannot start" not in answer.text, answer.text
        for answer in answers[1:]:
            assert answer.json()["detail"] == "startup failed: WarehouseUnreachable (the details are in the server log)"
    # Nothing is lost to whoever runs the service: the log has the whole error, message and traceback, with the
    # credentials in it masked. The addresses and the account id stay: they are what the operator needs.
    logged = [r for r in caplog.records if r.name == "bicopilot" and r.getMessage() == "startup failed"]
    assert len(logged) == 1 and logged[0].levelno == logging.ERROR
    assert logged[0].exc_info is None and "Traceback" in logged[0].exc_text  # rendered masked, once, for every handler
    assert "WarehouseUnreachable: cannot start" in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)
    assert fictitious.found(caplog.text) == [
        fictitious.host,
        fictitious.cache_host,
        fictitious.user,
        fictitious.address,
    ] + [
        fictitious.account,
        fictitious.project,
    ]
    # Only a class name can leave the process, and only one that looks like a class name.
    assert public_error(WarehouseUnreachable(fictitious.database_url)) == "WarehouseUnreachable"
    assert public_error(type(fictitious.database_url, (Exception,), {})("x")) == "Exception"


def test_chat(client, open_client, copilot, monkeypatch, caplog, fictitious):
    r = client.post("/chat", json={"question": "top 5 categories by revenue 2017", "session_id": "t1"}).json()
    assert r["status"] == "answered" and r["row_count"] == 5 and r["sql"]
    assert r["llm"] == "fake" and r["fallback_error"] == ""  # no fallback: the field is there and empty
    auth = {"Authorization": "Bearer test-admin-token"}
    assert client.get("/runs").status_code == 401
    runs = client.get("/runs", headers=auth).json()
    assert runs[0]["session_id"] == "t1"
    assert client.get(f"/runs/{runs[0]['id']}", headers=auth).json()["plan"]["top_n"] == 5

    # The last resort: the copilot itself raises. The answer names the kind of error and nothing from its text;
    # the log has the rest, with the credentials masked.
    class WarehouseUnreachable(RuntimeError):
        pass

    def fail(*_args, **_kwargs):
        raise WarehouseUnreachable(f"{fictitious.database_message}; {fictitious.provider_message}")

    monkeypatch.setattr(copilot, "ask", fail)
    with caplog.at_level(logging.ERROR, logger="bicopilot"):
        failed = open_client.post("/chat", json={"question": "revenue 2017"})
    assert failed.status_code == 500
    assert failed.json() == {"detail": "copilot failed: WarehouseUnreachable (the details are in the server log)"}
    assert not fictitious.found(failed.text)
    assert "chat failed" in caplog.text and "Traceback" in caplog.text and fictitious.host in caplog.text
    assert not fictitious.found(caplog.text, fictitious.credentials)


def test_chat_validation(client):
    assert client.post("/chat", json={"question": ""}).status_code == 422


def test_agent_card_and_a2a_message_send(client):
    card = client.get("/.well-known/agent.json").json()
    assert card["skills"][0]["id"] == "ask-data" and card["url"].endswith("/a2a")
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": "revenue by region 2017"}],
            }
        },
    }
    body = client.post("/a2a", json=payload).json()
    task = body["result"]
    assert task["kind"] == "task" and task["status"]["state"] == "completed"
    data = next(p["data"] for p in task["artifacts"][0]["parts"] if p["kind"] == "data")
    assert data["columns"] == ["region", "revenue"] and len(data["rows"]) == 5


def test_a2a_clarification_is_input_required(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "2",
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": "m",
                "parts": [{"kind": "text", "text": "delivery performance by region"}],
            }
        },
    }
    assert client.post("/a2a", json=payload).json()["result"]["status"]["state"] == "input-required"


def test_a2a_rejects_unknown_method(client):
    body = client.post("/a2a", json={"jsonrpc": "2.0", "id": "3", "method": "tasks/get", "params": {}}).json()
    assert body["error"]["code"] == -32601
