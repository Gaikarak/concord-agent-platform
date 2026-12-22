"""LangGraph state machine: plan -> act -> evaluate -> (retry | approve | finish).

Design rules:
* No `while True`. Loops are graph edges bounded by `attempt < max_attempts`.
* Every node is idempotent-by-checkpoint: LangGraph persists state after each
  node, so a crash re-enters at the first node that did not finish.
* Side effects are recorded in an append-only ledger (see `effects.py`) so tests
  can prove no completed node ran twice after a resume.
"""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .effects import record_effect


class AgentState(TypedDict):
    goal: str
    plan: list[str]
    attempt: int
    max_attempts: int
    results: Annotated[list[str], operator.add]
    score: float
    approved: bool
    status: str


def plan(state: AgentState) -> dict:
    record_effect("plan")
    steps = [f"step-{i}:{state['goal']}" for i in range(1, 4)]
    return {"plan": steps, "status": "planned"}


def act(state: AgentState) -> dict:
    record_effect(f"act#{state['attempt']}")
    # Deterministic stand-in for an LLM/tool call: quality improves per attempt.
    out = f"attempt{state['attempt']}:" + ",".join(state["plan"])
    return {"results": [out], "score": 0.4 * (state["attempt"] + 1), "attempt": state["attempt"] + 1}


def evaluate(state: AgentState) -> dict:
    record_effect("evaluate")
    return {"status": "evaluated"}


def route_after_eval(state: AgentState) -> Literal["act", "approval", "finish"]:
    if state["score"] >= 1.0:
        return "approval"
    if state["attempt"] >= state["max_attempts"]:
        return "finish"  # budget exhausted: terminate, never spin
    return "act"


def approval(state: AgentState) -> dict:
    record_effect("approval")
    # Suspends the run. State is checkpointed; the process may exit and the
    # decision can arrive days later via Command(resume=...).
    decision = interrupt({"question": "Ship result?", "result": state["results"][-1]})
    return {"approved": bool(decision), "status": "approved" if decision else "rejected"}


def finish(state: AgentState) -> dict:
    record_effect("finish")
    final = state["status"] if state["status"] in ("approved", "rejected") else "exhausted"
    return {"status": final}


# LangGraph >= 0.6 persists checkpoints asynchronously by default ("async"): the checkpoint for step N is written while
# step N+1 already runs, so a hard kill can lose it and the resumed run repeats a completed node. A durable agent needs
# every finished step on disk before the next one starts. Pass this to every invoke()/stream() call.
DURABILITY = "sync"


def build_graph(db_path: str):
    from sqlite3 import connect

    conn = connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)
    g = StateGraph(AgentState)
    for name, fn in [
        ("plan", plan),
        ("act", act),
        ("evaluate", evaluate),
        ("approval", approval),
        ("finish", finish),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "act")
    g.add_edge("act", "evaluate")
    g.add_conditional_edges("evaluate", route_after_eval)
    g.add_edge("approval", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=saver), conn


def initial_state(goal: str, max_attempts: int = 5) -> AgentState:
    return {
        "goal": goal,
        "plan": [],
        "attempt": 0,
        "max_attempts": max_attempts,
        "results": [],
        "score": 0.0,
        "approved": False,
        "status": "new",
    }
