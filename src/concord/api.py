"""HTTP surface. Thin: every endpoint is one call into Platform."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from gate.engine import GateError

from .config import Settings
from .core import Platform

WEB = Path(__file__).parent / "web"
ROOT = Path(__file__).resolve().parents[2]
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)

ROLES = {
    "lazarus-durable-agents": (
        "agent",
        "Durable workflow",
        "LangGraph state machine with SQLite checkpoints; pauses for days, resumes at the exact node",
    ),
    "regdoc-rag": (
        "regdoc",
        "Knowledge",
        "Hybrid retrieval over 21 CFR with a cross-reference graph; grounds every rule",
    ),
    "mnemosyne-agent-memory": (
        "memory",
        "Memory",
        "Remembers what you told it in earlier runs; decays and evicts",
    ),
    "covenant-typed-swarm": (
        "swarm",
        "Multi-agent",
        "Researcher, coder, reviewer exchanging frozen, hash-chained typed handoffs",
    ),
    "quarantine-code-sandbox": (
        "sandbox",
        "Execution",
        "AST guard plus isolated execution for generated code",
    ),
    "thrift-llm-gateway": (
        "gateway",
        "LLM access",
        "Semantic cache, tier routing, circuit breakers, cost accounting",
    ),
    "tollgate-approval-gate": (
        "gate",
        "Human control",
        "Risky writes wait for an approver; hash-chained audit log",
    ),
    "pgmcp-raw": (
        "mcp_pg",
        "Data access",
        "Raw MCP server: scoped principals and a SQL guard in front of the findings database",
    ),
    "blackbox-trajectory-gate": (
        "evalgate",
        "Regression gate",
        "Replays golden trajectories of this workflow; blocks path regressions in CI",
    ),
}


class RunIn(BaseModel):
    text: str = Field(min_length=5, max_length=600)


class DecideIn(BaseModel):
    user: str = Field(min_length=1, max_length=64)
    approve: bool


class MemoryIn(BaseModel):
    fact: str = Field(min_length=5, max_length=300)


class Bucket:
    def __init__(self, per_min: int):
        self.cap, self.rate, self.b, self.lock = per_min, per_min / 60.0, {}, threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            tokens, last = self.b.get(key, (self.cap, now))
            tokens = min(self.cap, tokens + (now - last) * self.rate)
            ok = tokens >= 1
            self.b[key] = (tokens - 1 if ok else tokens, now)
            return ok


# The vendored gate signals failures by message, and a vendored package is never edited, so the mapping from
# message to HTTP status is kept here, explicit, and pinned by tests/test_api.py::test_gate_error_status_table.
_GATE_ERROR_STATUS = (
    ("already", 409),  # replay or double-click: the decision was already made
    ("expired", 409),
    ("authorised", 403),  # "<user> is not an authorised approver"
)


def gate_error_status(message: str) -> int:
    for needle, status in _GATE_ERROR_STATUS:
        if needle in message:
            return status
    return 404  # "unknown approval"


def create_app(platform: Platform | None = None) -> FastAPI:
    app = FastAPI(title="concord", docs_url=None, redoc_url=None)
    plat = platform or Platform(Settings())
    bucket = Bucket(plat.cfg.rate_per_minute)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method == "POST":
            ip = request.client.host if request.client else "?"
            if not bucket.allow(ip):
                return JSONResponse(
                    {"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "10"}
                )
        resp = await call_next(request)
        resp.headers.update(
            {
                "Content-Security-Policy": CSP,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
        )
        if request.url.path.startswith("/static/vendor/"):
            resp.headers["Cache-Control"] = "public, max-age=604800"
        return resp

    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.get("/health")
    def health():
        return {"status": "ok", "runs": plat.stats()["runs"], "sandbox": plat.stats()["sandbox_backend"]}

    @app.post("/api/runs")
    def new_run(body: RunIn):
        try:
            return plat.run_task(body.text)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/runs")
    def runs():
        return plat.list_runs()

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        try:
            return plat.get_run(run_id)
        except KeyError:
            raise HTTPException(404, "unknown run") from None

    @app.get("/api/approvals")
    def approvals(status: str | None = "pending"):
        return plat.approvals(None if status == "all" else status)

    @app.post("/api/approvals/{approval_id}/decide")
    def decide(approval_id: str, body: DecideIn):
        try:
            return plat.decide(approval_id, body.user, body.approve)
        except GateError as e:
            raise HTTPException(gate_error_status(str(e)), str(e)) from None

    @app.get("/api/findings")
    def findings():
        return plat.findings()

    @app.get("/api/audit")
    def audit():
        return plat.audit()

    @app.post("/api/memory")
    def memory(body: MemoryIn):
        return {"id": plat.remember(body.fact)}

    @app.get("/api/stats")
    def stats():
        return plat.stats()

    @app.get("/api/components")
    def components():
        lock = {
            c["package"]: c
            for c in json.loads((ROOT / "components.lock.json").read_text(encoding="utf-8"))["components"]
        }
        return [
            {
                "repo": repo,
                "package": pkg,
                "role": role,
                "does": does,
                "commit": lock.get(pkg, {}).get("commit", "")[:7],
            }
            for repo, (pkg, role, does) in ROLES.items()
        ]

    @app.get("/api/eval")
    def eval_summary():
        p = ROOT / "golden" / "summary.json"
        if not p.exists():
            raise HTTPException(404, "run: python -m concord.evaluation summary") from None
        return json.loads(p.read_text(encoding="utf-8"))

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    app.state.platform = plat
    return app


def app_factory() -> FastAPI:
    return create_app()
