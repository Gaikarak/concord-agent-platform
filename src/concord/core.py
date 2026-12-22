"""Platform: wires nine components into one durable workflow.

  lazarus (LangGraph + SQLite checkpoints)  runs the workflow and survives crashes
  regdoc                                    grounds every rule in retrieved regulation text
  mnemosyne                                 remembers what the user told us in earlier runs
  covenant                                  researcher -> coder -> reviewer with typed, hash-chained handoffs
  quarantine                                executes generated code (reviewer and final check)
  thrift                                    fronts every LLM call: cache, tier routing, cost
  tollgate                                  holds risky writes behind a human approval, with a tamper-evident audit log
  pgmcp                                     the only path to the findings database (scoped principals, SQL guard)
  blackbox                                  replays golden trajectories of this very workflow in CI (see evaluation.py)

All component objects live on ONE worker thread (SQLite handles are thread-affine); every public method hops onto it.
"""

from __future__ import annotations

import contextlib
import json
import operator
import secrets
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agent.effects import (
    record_effect,
)  # lazarus: side-effect ledger + crash injection (env-gated, no-op in production)
from gate.engine import Engine, GateError, Step
from gate.store import Store
from mcp_pg.auth import Authenticator, Principal, hash_token
from mcp_pg.db import SqliteExecutor
from mcp_pg.server import Server
from memory.engine import MemoryEngine
from regdoc.service import RagService
from sandbox.backends import DockerBackend, LocalBackend
from sandbox.executor import execute as sandbox_execute
from swarm.orchestrator import HandoffError, run_swarm
from swarm.models import Task

from . import intent as intent_mod
from .config import Settings
from .llm import build_gateway, report_prompt
from .mcp_client import McpClient
from .roles import make_coder, make_researcher, make_reviewer
from .rules import RULES

# LangGraph defaults to asynchronous checkpoint writes, so a hard kill can lose the last finished step and a
# resumed run would repeat it. The crash-recovery guarantee needs each step on disk before the next one starts.
DURABILITY = "sync"

FINDINGS_DDL = """create table if not exists findings(run_id text primary key, rule text not null, compliant integer not null,
required_months integer not null, actual_months integer not null, status text not null, summary text not null, ts real not null)"""


class RunState(TypedDict, total=False):
    run_id: str
    goal: str
    intent: dict
    months: int | None
    evidence: dict
    brief: list
    patch: dict
    review: dict
    result: dict
    report: str
    llm: dict
    gate: dict
    status: str
    final: str
    events: Annotated[list, operator.add]
    calls: Annotated[list, operator.add]


def _call(tool: str, group: int = 0, **args) -> dict:
    return {"tool": tool, "args": args, "group": group}


class Platform:
    def __init__(self, settings: Settings | None = None, coder_op: str = ">="):
        self.cfg = settings or Settings()
        self.coder_op = coder_op
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="concord")
        self._pool.submit(self._build).result()

    # ------------------------------------------------------------------ construction (worker thread)
    def _build(self):
        d = self.cfg.data_dir
        self.rag = RagService.from_dir(self.cfg.index_dir)
        self.memory_path = d / "memory.json"
        self.memory = (
            MemoryEngine.load(str(self.memory_path)) if self.memory_path.exists() else MemoryEngine()
        )
        self.gateway = build_gateway()
        self.backend = (
            DockerBackend()
            if self.cfg.sandbox_backend == "docker"
            else LocalBackend(i_understand_this_is_not_a_sandbox=True)
        )

        findings_db = d / "findings.db"
        with contextlib.closing(
            sqlite3.connect(findings_db)
        ) as c:  # schema migration runs as the operator, not as an agent principal
            c.execute(FINDINGS_DDL)
            c.commit()
        ex = SqliteExecutor(str(findings_db))
        tok_r, tok_w = secrets.token_hex(16), secrets.token_hex(16)
        auth = Authenticator(
            {
                hash_token(tok_r): Principal(
                    "concord-reader",
                    frozenset({"schema:read", "db:read"}),
                    frozenset({"findings"}),
                    200,
                    3000,
                ),
                hash_token(tok_w): Principal(
                    "concord-writer", frozenset({"db:read", "db:write"}), frozenset({"findings"}), 200, 3000
                ),
            }
        )
        self.mcp_audit = d / "mcp-audit.jsonl"
        self.reader = McpClient(Server(ex, auth, str(self.mcp_audit)), tok_r)
        self.writer = McpClient(Server(ex, auth, str(self.mcp_audit)), tok_w)

        self.inbox: list[dict] = []
        self.gate = Engine(
            Store(str(d / "gate.db")),
            {"file_finding": self._act_write, "record_assessment": self._act_write},
            notify=self.inbox.append,
            approvers=set(self.cfg.approvers),
            ttl_s=self.cfg.approval_ttl_s,
        )

        self.conn = sqlite3.connect(d / "workflow.db", check_same_thread=False)
        self.conn.execute(
            "create table if not exists run_index(run_id text primary key, goal text, created real)"
        )
        self.graph = self._compile()
        self._reconcile()

    def _compile(self):
        g = StateGraph(RunState)
        for name in (
            "intake",
            "research",
            "build",
            "execute",
            "report",
            "file",
            "await_decision",
            "finalize",
        ):
            g.add_node(name, getattr(self, f"n_{name}"))
        g.add_edge(START, "intake")
        g.add_conditional_edges("intake", lambda s: "research" if s["status"] == "ok" else "finalize")
        g.add_conditional_edges(
            "research",
            lambda s: s["status"] if s["status"] in ("qa", "ok") else "finalize",
            {"qa": "report", "ok": "build", "finalize": "finalize"},
        )
        g.add_conditional_edges("build", lambda s: "execute" if s["status"] == "ok" else "finalize")
        g.add_conditional_edges("execute", lambda s: "report" if s["status"] == "ok" else "finalize")
        g.add_conditional_edges("report", lambda s: "file" if s.get("result") else "finalize")
        g.add_conditional_edges(
            "file", lambda s: "await_decision" if s["gate"]["status"] == "waiting_approval" else "finalize"
        )
        g.add_edge("await_decision", "finalize")
        g.add_edge("finalize", END)
        return g.compile(checkpointer=SqliteSaver(self.conn))

    # ------------------------------------------------------------------ nodes
    @staticmethod
    def _ev(stage: str, component: str, t0: float, detail: str, **extra) -> dict:
        return {
            "stage": stage,
            "component": component,
            "ms": round((time.perf_counter() - t0) * 1000, 1),
            "detail": detail,
            **extra,
        }

    def n_intake(self, s: RunState) -> dict:
        record_effect("intake")
        t0 = time.perf_counter()
        it = intent_mod.parse(s["goal"])
        self.memory.observe(s["goal"])
        if it.fact:
            self.memory.remember(it.fact)
        recalled = [m.text for m in self.memory.recall(s["goal"], k=3)]
        months = it.months
        source = "stated in request"
        if months is None and it.kind != "qa":
            for text in recalled:
                prior = intent_mod.parse(text)
                if prior.kind == it.kind and prior.months is not None:
                    months, source = prior.months, "recalled from memory"
                    break
        self.memory.save(str(self.memory_path))
        status = "ok" if (it.kind == "qa" or months is not None) else "needs_input"
        detail = f"intent={it.kind}" + (f", {months} months ({source})" if months is not None else "")
        return {
            "intent": {"kind": it.kind, "months": months, "source": source},
            "months": months,
            "status": status,
            "calls": [_call("recall_memory", query=s["goal"])],
            "events": [self._ev("intake", "mnemosyne", t0, detail)],
        }

    def n_research(self, s: RunState) -> dict:
        record_effect("research")
        t0 = time.perf_counter()
        kind = s["intent"]["kind"]
        if kind == "qa":
            a = self.rag.ask(s["goal"])
            ev = {"answer": a.answer, "abstained": a.abstained, "sections": [c.section for c in a.citations]}
            return {
                "evidence": ev,
                "status": "qa",
                "calls": [_call("retrieve_regulation", topic="qa")],
                "events": [
                    self._ev(
                        "research",
                        "regdoc",
                        t0,
                        "abstained" if a.abstained else f"cited {', '.join(ev['sections'][:3])}",
                    )
                ],
            }
        rule = RULES[kind]
        a = self.rag.ask(rule.question)
        hit = {p.chunk.sec_id for p in a.retrieved}
        for sec in rule.sections:  # guarantee the sections the rule depends on
            if sec not in hit:
                hit |= {p.chunk.sec_id for p in self.rag.retriever.retrieve(f"section {sec}", self.rag.cfg)}
        # A retrieved passage is often one chunk of a longer section; open the whole section so the clause is not cut off.
        needed = {
            sec: " ".join(c.text for c in self.rag.corpus.chunks if c.sec_id == sec)[:4000]
            if sec in hit
            else ""
            for sec in rule.sections
        }
        found = [sec for sec, t in needed.items() if t]
        return {
            "evidence": {"passages": needed, "sections": found},
            "status": "ok",
            "calls": [_call("retrieve_regulation", topic=kind)],
            "events": [
                self._ev(
                    "research",
                    "regdoc",
                    t0,
                    f"retrieved § {', § '.join(found)}" if found else "no evidence found",
                )
            ],
        }

    def n_build(self, s: RunState) -> dict:
        record_effect("build")
        t0 = time.perf_counter()
        kind = s["intent"]["kind"]
        trail_calls = [_call("run_swarm", rule=kind)]
        runner = lambda code: sandbox_execute(code, self.backend, timeout_s=10.0)
        try:
            outcome = run_swarm(
                Task(task_id=s["run_id"], goal=f"Assess {kind} against the regulations", max_review_rounds=3),
                make_researcher(kind, s["evidence"]["passages"]),
                make_coder(self.coder_op),
                make_reviewer(runner),
            )
        except (LookupError, HandoffError) as e:
            return {
                "status": "inconclusive",
                "final": f"inconclusive: {e}",
                "calls": trail_calls,
                "events": [self._ev("build", "covenant", t0, f"stopped: {e}")],
            }
        ok = outcome.status == "approved"
        return {
            "patch": {
                "path": outcome.patch.files[0].path,
                "code": outcome.patch.files[0].content,
                "digest": outcome.patch.digest(),
                "rounds": outcome.rounds,
                "trail": list(outcome.trail),
            },
            "brief": [],
            "status": "ok" if ok else "inconclusive",
            "calls": trail_calls,
            "events": [
                self._ev(
                    "build",
                    "covenant",
                    t0,
                    f"{outcome.status} after {outcome.rounds} review round(s); "
                    f"{len(outcome.trail)} hash-chained handoffs; reviewer ran the code in the sandbox",
                )
            ],
        }

    def n_execute(self, s: RunState) -> dict:
        record_effect("execute")
        t0 = time.perf_counter()
        actual = int(s["months"])
        res = sandbox_execute(
            s["patch"]["code"] + f"\nprint(json.dumps(assess({actual})))\n", self.backend, timeout_s=10.0
        )
        if res["status"] != "ok":
            return {
                "status": "error",
                "final": f"error: check failed in sandbox ({res['status']})",
                "calls": [_call("run_check", rule=s["intent"]["kind"], months=actual)],
                "events": [self._ev("execute", "quarantine", t0, f"sandbox {res['status']}")],
            }
        out = json.loads(res["stdout"].strip().splitlines()[-1])
        rule = RULES[s["intent"]["kind"]]
        out.update(
            title=rule.title,
            basis=rule.basis,
            rule=rule.id,
            sources=[f"§ {x}" for x in s["evidence"]["sections"]],
        )
        v = "compliant" if out["compliant"] else f"NON-COMPLIANT (short by {out['shortfall_months']} months)"
        return {
            "result": out,
            "status": "ok",
            "calls": [_call("run_check", rule=rule.id, months=actual)],
            "events": [
                self._ev(
                    "execute",
                    "quarantine",
                    t0,
                    f"{res['backend']} backend, {res['duration_s'] * 1000:.0f} ms: {v}",
                )
            ],
        }

    def n_report(self, s: RunState) -> dict:
        record_effect("report")
        t0 = time.perf_counter()
        if s.get("result"):
            r = s["result"]
            facts = {
                "kind": "rule",
                **{
                    k: r[k]
                    for k in (
                        "title",
                        "basis",
                        "required_months",
                        "actual_months",
                        "compliant",
                        "shortfall_months",
                        "sources",
                    )
                },
            }
            scope, topic = r["rule"], r["rule"]
        else:
            ev = s["evidence"]
            facts = {
                "kind": "qa",
                "answer": ev["answer"],
                "abstained": ev["abstained"],
                "sources": ev["sections"],
            }
            scope, topic = "qa", "qa"
        out = self.gateway.complete(report_prompt(facts), scope=scope)
        info = {k: out.get(k) for k in ("tier", "provider", "cost")}
        detail = f"{out['tier']} tier, ${out['cost']:.6f}" + (
            f", cache hit (similarity {out['cache_similarity']:.2f})" if out["tier"] == "cache" else ""
        )
        upd: dict[str, Any] = {
            "report": out["text"],
            "llm": info,
            "calls": [_call("draft_report", topic=topic)],
            "events": [self._ev("report", "thrift", t0, detail)],
        }
        if not s.get("result"):
            upd.update(status="answered", final=f"answered|{out['text']}")
        return upd

    def n_file(self, s: RunState) -> dict:
        record_effect("file")
        t0 = time.perf_counter()
        r, run_id = s["result"], s["run_id"]
        args = {
            "run_id": run_id,
            "rule": r["rule"],
            "compliant": int(r["compliant"]),
            "required": r["required_months"],
            "actual": r["actual_months"],
            "summary": s["report"],
        }
        risk = "low" if r["compliant"] else self.cfg.finding_risk
        action = "record_assessment" if r["compliant"] else "file_finding"
        exists = self.gate.s.db.execute("select 1 from runs where run_id=?", (run_id,)).fetchone()
        status = (
            self.gate.advance(run_id)
            if exists
            else self.gate.start(
                [
                    Step(
                        action,
                        args,
                        risk,
                        f"{action.replace('_', ' ')}: {r['title']}, {r['actual_months']} vs {r['required_months']} months",
                    )
                ],
                run_id=run_id,
            )
        )
        calls = (
            [_call("request_approval", action=action)]
            if status == "waiting_approval"
            else [_call(action, rule=r["rule"], verdict="compliant" if r["compliant"] else "non_compliant")]
        )
        approval = self._approval_for(run_id)
        return {
            "gate": {
                "status": status,
                "action": action,
                "risk": risk,
                "approval_id": approval["approval_id"] if approval else None,
            },
            "calls": calls,
            "events": [
                self._ev(
                    "file",
                    "tollgate",
                    t0,
                    "waiting for human approval"
                    if status == "waiting_approval"
                    else f"{risk}-risk step executed without approval",
                )
            ],
        }

    def n_await_decision(self, s: RunState) -> dict:
        record_effect("await_decision")
        interrupt({"approval_id": s["gate"]["approval_id"], "question": "Approve filing this finding?"})
        return {}

    def n_finalize(self, s: RunState) -> dict:
        record_effect("finalize")
        t0 = time.perf_counter()
        if s.get("final"):
            return {
                "status": s["status"]
                if s["status"] in ("needs_input", "inconclusive", "error")
                else s["status"],
                "events": [self._ev("finalize", "lazarus", t0, s["final"][:80])],
            }
        if s["status"] == "needs_input":
            msg = "Tell me the retention period (for example '6 months') or state it once and I will remember it."
            return {
                "final": f"needs_input|{msg}",
                "report": msg,
                "events": [self._ev("finalize", "lazarus", t0, "needs input")],
            }
        run = self.gate.s.db.execute("select status from runs where run_id=?", (s["run_id"],)).fetchone()
        gstat = run["status"] if run else "none"
        calls = []
        if gstat == "done":
            final_status = "recorded" if s["result"]["compliant"] else "finding_filed"
            if s["gate"]["status"] == "waiting_approval":
                calls.append(_call("file_finding", rule=s["result"]["rule"], verdict="non_compliant"))
        else:
            final_status = {"rejected": "finding_rejected", "expired": "finding_expired"}.get(
                gstat, "pending"
            )
        return {
            "status": final_status,
            "final": f"{final_status}|{s['report']}",
            "calls": calls,
            "events": [self._ev("finalize", "lazarus", t0, final_status)],
        }

    # ------------------------------------------------------------------ gate actions + helpers
    def _act_write(self, a: dict) -> str:
        status = "ok" if a["compliant"] else "open"
        self.writer.call(
            "execute",
            sql="insert or ignore into findings(run_id,rule,compliant,required_months,actual_months,status,summary,ts) values (?,?,?,?,?,?,?,?)",
            params=[
                a["run_id"],
                a["rule"],
                a["compliant"],
                a["required"],
                a["actual"],
                status,
                a["summary"],
                time.time(),
            ],
        )
        return status

    def _approval_for(self, run_id: str) -> dict | None:
        r = self.gate.s.db.execute(
            "select * from approvals where run_id=? order by requested desc limit 1", (run_id,)
        ).fetchone()
        return dict(r) if r else None

    def _cfg(self, run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

    def _reconcile(self):
        """Gate decided but the process died before the workflow resumed? Finish the resume. Safe to call any time."""
        for (run_id,) in self.conn.execute("select run_id from run_index").fetchall():
            snap = self.graph.get_state(self._cfg(run_id))
            if snap.next == ("await_decision",):
                row = self.gate.s.db.execute("select status from runs where run_id=?", (run_id,)).fetchone()
                if row and row["status"] != "waiting_approval":
                    self.graph.invoke(Command(resume=True), self._cfg(run_id), durability=DURABILITY)

    # ------------------------------------------------------------------ public API (all hop onto the worker thread)
    def _on_worker(self, fn, *a, **kw):
        return self._pool.submit(fn, *a, **kw).result()

    def run_task(self, goal: str) -> dict:
        return self._on_worker(self._run_task, goal)

    def _run_task(self, goal: str) -> dict:
        goal = goal.strip()
        if not 5 <= len(goal) <= 600:
            raise ValueError("request must be 5-600 characters")
        run_id = uuid.uuid4().hex[:12]
        self.conn.execute("insert into run_index values (?,?,?)", (run_id, goal, time.time()))
        self.conn.commit()
        self.graph.invoke(
            {"run_id": run_id, "goal": goal, "status": "new", "events": [], "calls": []},
            self._cfg(run_id),
            durability=DURABILITY,
        )
        return self._view(run_id)

    def decide(self, approval_id: str, user: str, approve: bool) -> dict:
        return self._on_worker(self._decide, approval_id, user, approve)

    def _decide(self, approval_id: str, user: str, approve: bool) -> dict:
        a = self.gate.s.db.execute(
            "select run_id from approvals where approval_id=?", (approval_id,)
        ).fetchone()
        if not a:
            raise GateError("unknown approval")
        self.gate.decide(approval_id, user, approve)
        self.graph.invoke(Command(resume=approve), self._cfg(a["run_id"]), durability=DURABILITY)
        return self._view(a["run_id"])

    def resume(self, run_id: str) -> dict:
        """Continue a run from its last checkpoint (what an operator or supervisor does after a crash)."""
        return self._on_worker(
            lambda: (self.graph.invoke(None, self._cfg(run_id), durability=DURABILITY), self._view(run_id))[1]
        )

    def get_run(self, run_id: str) -> dict:
        return self._on_worker(self._view, run_id)

    def _view(self, run_id: str) -> dict:
        snap = self.graph.get_state(self._cfg(run_id))
        if not snap.values:
            raise KeyError(run_id)
        v = snap.values
        patch = v.get("patch") or {}
        return {
            "run_id": run_id,
            "goal": v["goal"],
            "status": v.get("status"),
            "waiting_on": list(snap.next),
            "report": v.get("report"),
            "final": v.get("final"),
            "result": v.get("result"),
            "llm": v.get("llm"),
            "events": v.get("events", []),
            "calls": v.get("calls", []),
            "intent": v.get("intent"),
            "evidence_sections": (v.get("evidence") or {}).get("sections", []),
            "swarm": {"rounds": patch.get("rounds"), "trail": patch.get("trail"), "code": patch.get("code")}
            if patch
            else None,
            "approval": self._approval_for(run_id),
        }

    def list_runs(self, limit: int = 30) -> list[dict]:
        return self._on_worker(self._list_runs, limit)

    def _list_runs(self, limit):
        rows = self.conn.execute(
            "select run_id, goal, created from run_index order by created desc limit ?", (limit,)
        ).fetchall()
        out = []
        for rid, goal, created in rows:
            v = self.graph.get_state(self._cfg(rid))
            out.append(
                {
                    "run_id": rid,
                    "goal": goal,
                    "created": created,
                    "status": v.values.get("status"),
                    "waiting_on": list(v.next),
                }
            )
        return out

    def approvals(self, status: str | None = "pending") -> list[dict]:
        return self._on_worker(
            lambda: [
                dict(r)
                for r in self.gate.s.db.execute(
                    "select * from approvals"
                    + (" where status=?" if status else "")
                    + " order by requested desc limit 50",
                    (status,) if status else (),
                )
            ]
        )

    def findings(self) -> list[dict]:
        def q():
            r = self.reader.call(
                "query",
                sql="select run_id, rule, compliant, required_months, actual_months, status, summary, ts from findings order by ts desc limit 50",
            )
            return [dict(zip(r["columns"], row)) for row in r["rows"]]

        return self._on_worker(q)

    def audit(self, n: int = 40) -> dict:
        def a():
            ok, bad = self.gate.s.verify_chain()
            rows = [
                dict(r)
                for r in self.gate.s.db.execute(
                    "select seq, ts, run_id, actor, event, hash from audit order by seq desc limit ?", (n,)
                )
            ]
            return {"chain_valid": ok, "first_bad_seq": bad, "entries": rows}

        return self._on_worker(a)

    def remember(self, fact: str) -> int:
        def r():
            i = self.memory.remember(fact)
            self.memory.save(str(self.memory_path))
            return i

        return self._on_worker(r)

    def stats(self) -> dict:
        def s():
            st = self.gateway.stats
            return {
                "gateway": {
                    "requests": st.requests,
                    "cache_hits": st.cache_hits,
                    "escalations": st.escalations,
                    "failovers": st.failovers,
                    "cost_usd": round(st.cost, 6),
                    "baseline_cost_usd": round(st.baseline_cost, 6),
                    "by_tier": st.by_tier,
                },
                "memory_items": len(self.memory.items),
                "runs": self.conn.execute("select count(*) from run_index").fetchone()[0],
                "rag": self.rag.corpus.stats(),
                "sandbox_backend": self.backend.name,
                "mcp_tools": {"reader": self.reader.tools(), "writer": self.writer.tools()},
            }

        return self._on_worker(s)

    def close(self):
        def shut():
            for c in (self.gate.s.db, self.conn):
                c.close()

        self._on_worker(shut)
        self._pool.shutdown(wait=True)
