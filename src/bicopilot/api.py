"""FastAPI surface: /chat for the UI, /a2a + agent card for other agents, /runs for the trace view,
and the built React app served at / when web/dist exists."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import perf
from .a2a import agent_card, extract_text, jsonrpc_error, task_from_result
from .analytics import SiteAnalytics
from .attachments import AttachmentError, extract
from .config import ROOT, Settings, deployed_commit
from .db import QueryError
from .disclosure import protect_logs, public_error, remember
from .export import FORMATS, MEDIA, conversation_markdown, export_rows
from .limits import Verdict, VisitorLimiter, bearer_ok, client_ip
from .service import Copilot
from .service import runs as runs_table
from .sqlguard import GuardError

log = logging.getLogger("bicopilot")
WEB_DIST = ROOT / "web" / "dist"
ADMIN_HTML = ROOT / "admin" / "index.html"


class VisitRequest(BaseModel):
    visitor_id: str = Field(min_length=12, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    session_id: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    path: str = Field(default="/", max_length=160)
    referrer: str = Field(default="direct", max_length=200)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    pending_question: str = ""
    history: list[dict[str, str]] = Field(default_factory=list)
    session_id: str = ""
    role: str = "analyst"
    retain_memory: bool = True
    attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=4)


class SqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)
    role: str = "analyst"


class ExplainRequest(BaseModel):
    sql: str = ""
    columns: list[str]
    rows: list[list[Any]] = Field(max_length=500)
    role: str = "analyst"


class ExportRequest(BaseModel):
    columns: list[str]
    rows: list[list[Any]] = Field(max_length=5000)
    format: str = "csv"
    title: str = ""
    sql: str = ""


class ConversationExportRequest(BaseModel):
    turns: list[dict[str, Any]] = Field(max_length=200)
    format: str = "md"


def create_app(settings: Settings | None = None, copilot: Copilot | None = None) -> FastAPI:
    settings = settings or Settings()
    # What an error may say, and to whom, is decided in disclosure.py: an answer names the kind of error, and the
    # log keeps the whole of it with credentials masked.
    remember(settings)
    protect_logs()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Bind the port first, build the copilot in the background: the first start on a remote warehouse
        # loads the data, profiles it and embeds the chunks, and a platform's port scan must not time out
        # meanwhile. Until ready, /healthz answers 503 and the data endpoints say "starting".
        app.state.copilot = copilot
        app.state.analytics = None
        app.state.boot_error = None
        app.state.boot_started = time.time()

        def attach(c: Copilot) -> None:
            app.state.analytics = SiteAnalytics(c.engine, settings.secret_salt, runs_table)
            app.state.copilot = c
            log.info("copilot ready in %.1fs", time.time() - app.state.boot_started)

        if copilot is not None:
            attach(copilot)
        else:

            def boot() -> None:
                try:
                    attach(Copilot(settings))
                except Exception as exc:
                    # The error itself, message and traceback, goes to the server log (credentials masked)
                    # and nowhere else. /healthz and the 503 of every data endpoint name the kind of error.
                    log.exception("startup failed")
                    app.state.boot_error = public_error(exc)

            threading.Thread(target=boot, name="bootstrap", daemon=True).start()
        yield
        if app.state.copilot is not None:
            app.state.copilot.tracer.flush()  # traces still buffered when the server stops

    def copilot_of(request: Request) -> Copilot:
        c = request.app.state.copilot
        if c is None:
            err = request.app.state.boot_error  # the kind of error (public_error), never its text
            raise HTTPException(
                503,
                f"startup failed: {err} (the details are in the server log)"
                if err
                else "the copilot is starting (loading the warehouse); retry in a few seconds",
                headers={"Retry-After": "5"},
            )
        return c

    app = FastAPI(title="bi-copilot", version="0.1.0", lifespan=lifespan)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"] if "*" in origins else origins, allow_methods=["*"], allow_headers=["*"]
    )
    limiter = VisitorLimiter(settings.visitor_per_minute, settings.visitor_daily_limit, settings.secret_salt)

    def admit(request: Request) -> Verdict:
        """Visitor and site-wide limits for the two public question endpoints."""
        verdict = limiter.check(client_ip(request, settings.trusted_proxy_hops))
        if not verdict.allowed:
            return verdict
        c = copilot_of(request)
        if settings.global_daily_limit > 0 and c.model_answers_today() >= settings.global_daily_limit:
            return Verdict(
                False, 3600, "site_limit", "The copilot has reached its daily limit. Please come back tomorrow."
            )
        return verdict

    def refuse(verdict: Verdict) -> JSONResponse:
        body: dict[str, Any] = {"detail": verdict.detail, "code": verdict.code}
        if verdict.left_today is not None:
            body["questions_left"] = verdict.left_today
        return JSONResponse(body, status_code=429, headers={"Retry-After": str(verdict.retry_after)})

    def require_admin(request: Request) -> None:
        if not settings.admin_token or not bearer_ok(request, settings.admin_token):
            raise HTTPException(401, "admin token required")

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> FileResponse:
        if not settings.admin_token:
            raise HTTPException(503, "ADMIN_TOKEN must be configured to enable the dashboard")
        return FileResponse(
            ADMIN_HTML,
            headers={
                "Cache-Control": "no-store",
                "X-Robots-Tag": "noindex, nofollow",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            },
        )

    @app.post("/analytics/visit", status_code=204)
    def record_visit(data: VisitRequest, request: Request) -> Response:
        # A visit is a public page load, not a confirmed distinct human.
        # Accept same-site requests only; cross-site visitor beacons cannot read responses.
        origin = request.headers.get("origin", "")
        expected = str(request.base_url).rstrip("/")
        if origin and origin != expected and origin not in origins:
            raise HTTPException(403, "origin not allowed")
        try:
            if request.app.state.analytics is None:
                return Response(status_code=204)
            request.app.state.analytics.record_visit(
                data.visitor_id,
                data.session_id,
                data.path,
                data.referrer,
            )
        except Exception:
            log.exception("failed to record visit")
        return Response(status_code=204)

    @app.get("/admin/api/overview")
    def admin_overview(request: Request, days: int = 30):
        require_admin(request)
        if days not in (7, 30, 90):
            raise HTTPException(422, "days must be 7, 30, or 90")
        copilot_of(request)  # 503 while starting
        return request.app.state.analytics.summary(days)

    @app.get("/admin/api/performance")
    def admin_performance(request: Request, days: int = 30):
        """Latency percentiles, tokens and cost per question over the recorded runs, by answer path."""
        require_admin(request)
        if days not in (7, 30, 90):
            raise HTTPException(422, "days must be 7, 30, or 90")
        c = copilot_of(request)
        since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
        return {"days": days, **perf.summarise(perf.load_runs(c.engine, since))}

    @app.api_route("/healthz", methods=["GET", "HEAD"])  # uptime monitors probe with HEAD
    def healthz(request: Request):
        # `commit` is the deployed Git commit, or null when the platform does not say. It is the only
        # deployment detail reported here: no branch, service id or setting value belongs in this body.
        # After a failed start `error` is the kind of error (public_error); its text is in the server log.
        if request.app.state.copilot is None:
            err = request.app.state.boot_error
            body = {
                "ok": False,
                "status": "failed" if err else "starting",
                "error": err,
                "elapsed_s": round(time.time() - request.app.state.boot_started, 1),
                "commit": deployed_commit(),
            }
            return JSONResponse(body, status_code=503, headers={"Retry-After": "5"})
        c = request.app.state.copilot
        return {
            "ok": True,
            "as_of": c.as_of,
            "llm": c.llm.name,
            "vector_backend": c.retriever.backend,
            "reranker": c.retriever.reranker.name,
            "cache": c.cache.name,
            "dialect": c.engine.dialect.name,
            "tracing": c.tracer.name,
            "commit": deployed_commit(),
        }

    @app.post("/chat")
    def chat(req: ChatRequest, request: Request):
        c = copilot_of(request)
        verdict = admit(request)
        if not verdict.allowed:
            return refuse(verdict)
        try:
            result = c.ask(
                req.question,
                pending_question=req.pending_question,
                history=req.history[-6:],
                session_id=req.session_id,
                role=req.role,
                attachments=req.attachments,
                retain_memory=req.retain_memory,
            )
        except Exception as exc:  # the graph has its own error paths; this is the last resort
            log.exception("chat failed")  # the whole error, for whoever runs the service
            detail = f"copilot failed: {public_error(exc)} (the details are in the server log)"
            raise HTTPException(500, detail) from exc
        if verdict.left_today is not None:
            result["questions_left"] = verdict.left_today
        return result

    # ----- SQL console, dictionary, exports, attachments ----------------------------------------
    @app.post("/sql")
    def sql(req: SqlRequest, request: Request):
        c = copilot_of(request)
        verdict = admit(request)
        if not verdict.allowed:
            return refuse(verdict)
        try:
            return c.run_sql(req.sql, role=req.role)
        except GuardError as exc:
            raise HTTPException(400, f"rejected by the guard: {exc}") from exc
        except QueryError as exc:
            raise HTTPException(400, f"query failed: {exc}") from exc

    @app.post("/sql/explain")
    def sql_explain(req: ExplainRequest, request: Request):
        c = copilot_of(request)
        verdict = admit(request)
        if not verdict.allowed:
            return refuse(verdict)
        return c.explain_sql(req.sql, req.columns, req.rows, role=req.role)

    @app.get("/dictionary")
    def dictionary(request: Request, role: str = "analyst") -> dict[str, Any]:
        c = copilot_of(request)
        d = c.dictionary
        if role == "viewer":  # the viewer sees that a column exists and is masked, not its samples
            d = {
                **d,
                "tables": [
                    {
                        **t,
                        "columns": [
                            {
                                **col,
                                "samples": [] if col.get("masked_for_viewer") else col["samples"],
                                "min": None if col.get("masked_for_viewer") else col["min"],
                                "max": None if col.get("masked_for_viewer") else col["max"],
                            }
                            for col in t["columns"]
                        ],
                    }
                    for t in d["tables"]
                ],
            }
        return d

    @app.post("/export")
    def export(req: ExportRequest, request: Request):
        fmt = req.format.lower()
        if fmt not in FORMATS:
            raise HTTPException(400, f"format must be one of {', '.join(FORMATS)}")
        data = export_rows(
            req.columns,
            req.rows,
            fmt,
            title=req.title,
            sql=req.sql,
            meta={"source": "bi-copilot", "as_of": copilot_of(request).as_of},
        )
        name = (re.sub(r"[^a-z0-9]+", "-", req.title.lower()).strip("-") or "result")[:60]
        return Response(
            content=data, media_type=MEDIA[fmt], headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'}
        )

    @app.post("/export/conversation")
    def export_conversation(req: ConversationExportRequest):
        if req.format == "json":
            data = json.dumps(req.turns, indent=2, default=str).encode()
            return Response(
                content=data,
                media_type=MEDIA["json"],
                headers={"Content-Disposition": 'attachment; filename="conversation.json"'},
            )
        data = conversation_markdown(req.turns).encode()
        return Response(
            content=data,
            media_type=MEDIA["md"],
            headers={"Content-Disposition": 'attachment; filename="conversation.md"'},
        )

    @app.post("/attachments")
    async def attachments(request: Request, file: UploadFile = File(...)):
        c = copilot_of(request)
        verdict = admit(request)
        if not verdict.allowed:
            return refuse(verdict)
        data = await file.read()
        try:
            extracted = extract(file.filename or "attachment", file.content_type or "", data, llm=c.llm)
        except AttachmentError as exc:  # our own sentence about the file: too large, or a type we do not read
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # a parser's own words stay in the log
            log.exception("attachment could not be read")
            raise HTTPException(400, f"the file could not be read: {public_error(exc)}") from exc
        return extracted.as_dict()

    @app.get("/catalog")
    def catalog(request: Request) -> dict[str, Any]:
        c = copilot_of(request)
        return {
            "metrics": [
                {
                    "id": k,
                    "label": v["label"],
                    "description": v["description"],
                    "format": v.get("format"),
                    "aliases": v.get("aliases", []),
                }
                for k, v in c.semantic.metrics.items()
            ],
            "dimensions": [
                {"id": k, "column": v["column"], "aliases": v.get("aliases", []), "values": v.get("values", [])}
                for k, v in c.semantic.dimensions.items()
            ],
            "rules": [r["text"] for r in c.semantic.rules],
            "as_of": c.as_of,
        }

    @app.get("/runs")
    def runs(request: Request, limit: int = 50) -> list[dict[str, Any]]:
        require_admin(request)
        c = copilot_of(request)
        return [{k: v for k, v in r.items() if k not in ("trace", "plan")} for r in c.recent_runs(min(limit, 200))]

    @app.get("/runs/{run_id}")
    def run(run_id: str, request: Request) -> dict[str, Any]:
        require_admin(request)
        c = copilot_of(request)
        row = c.run(run_id)
        if not row:
            raise HTTPException(404, "run not found")
        return row

    # ----- A2A ------------------------------------------------------------------------------
    @app.get("/.well-known/agent.json")
    def card() -> dict[str, Any]:
        return agent_card(settings)

    @app.post("/a2a")
    async def a2a(request: Request) -> JSONResponse:
        c = copilot_of(request)
        verdict = admit(request)
        if not verdict.allowed:
            return JSONResponse(
                jsonrpc_error(None, -32000, verdict.detail),
                status_code=429,
                headers={"Retry-After": str(verdict.retry_after)},
            )
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(jsonrpc_error(None, -32700, "parse error"), status_code=400)
        req_id = body.get("id")
        if body.get("jsonrpc") != "2.0" or body.get("method") != "message/send":
            return JSONResponse(
                jsonrpc_error(req_id, -32601, "method not found; supported: message/send"), status_code=404
            )
        params = body.get("params") or {}
        message = params.get("message") or {}
        text = extract_text(message)
        if not text:
            return JSONResponse(jsonrpc_error(req_id, -32602, "message has no text part"), status_code=400)
        meta = message.get("metadata") or {}
        result = c.ask(
            text,
            pending_question=meta.get("pending_question", ""),
            session_id=f"a2a:{message.get('contextId', '')}"[:64],
        )
        task = task_from_result(
            result, task_id=params.get("id") or message.get("taskId"), context_id=message.get("contextId")
        )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": task})

    # ----- UI ---------------------------------------------------------------------------------
    app.mount("/admin", StaticFiles(directory=ROOT / "admin"), name="admin-assets")
    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")
        demo_dir = WEB_DIST / "demo"
        if demo_dir.exists():
            app.mount("/demo", StaticFiles(directory=demo_dir), name="demo")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(WEB_DIST / "index.html")

    else:

        @app.get("/")
        def index_missing() -> dict[str, str]:
            return {"hint": "UI not built. Run `cd web && npm install && npm run build`, or use POST /chat."}

    return app


def run_server() -> None:  # pragma: no cover
    import uvicorn

    settings = Settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


app = create_app()  # for `uvicorn bicopilot.api:app`
