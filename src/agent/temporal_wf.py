"""Temporal wraps the LangGraph agent.

Division of labour:
  LangGraph  = fine-grained, per-node state (loop/branch/checkpoint inside one run)
  Temporal   = coarse durability: retries, the 3-day human pause as a durable
               timer, worker crashes, deploys.  No process has to stay alive.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from langgraph.types import Command
    from .graph import build_graph, initial_state


@dataclass
class RunInput:
    goal: str
    db_path: str
    thread_id: str
    approval_timeout_hours: int = 72


def _cfg(tid: str):
    return {"configurable": {"thread_id": tid}}


@activity.defn
async def run_until_pause(inp: RunInput) -> dict:
    graph, conn = build_graph(inp.db_path)
    try:
        snap = graph.get_state(_cfg(inp.thread_id))
        # Idempotent on retry: if a checkpoint exists, continue it, don't restart.
        graph.invoke(None if snap.values else initial_state(inp.goal), _cfg(inp.thread_id))
        snap = graph.get_state(_cfg(inp.thread_id))
        return {"next": list(snap.next), "status": snap.values["status"]}
    finally:
        conn.close()


@activity.defn
async def apply_decision(inp: RunInput, approved: bool) -> dict:
    graph, conn = build_graph(inp.db_path)
    try:
        snap = graph.get_state(_cfg(inp.thread_id))
        if not snap.next:  # already finished (activity retried after success)
            return {"status": snap.values["status"]}
        graph.invoke(Command(resume=approved), _cfg(inp.thread_id))
        return {"status": graph.get_state(_cfg(inp.thread_id)).values["status"]}
    finally:
        conn.close()


@workflow.defn
class DurableAgentWorkflow:
    def __init__(self) -> None:
        self._decision: bool | None = None

    @workflow.signal
    def decide(self, approved: bool) -> None:
        self._decision = approved

    @workflow.query
    def state(self) -> str:
        return "waiting" if self._decision is None else "decided"

    @workflow.run
    async def run(self, inp: RunInput) -> str:
        retry = RetryPolicy(maximum_attempts=5, initial_interval=timedelta(seconds=1))
        paused = await workflow.execute_activity(
            run_until_pause, inp, start_to_close_timeout=timedelta(minutes=5), retry_policy=retry
        )
        if "approval" not in paused["next"]:
            return paused["status"]
        try:  # durable timer: survives worker restarts, costs nothing while waiting
            await workflow.wait_condition(
                lambda: self._decision is not None, timeout=timedelta(hours=inp.approval_timeout_hours)
            )
        except TimeoutError:
            self._decision = False  # fail closed after prolonged silence
        out = await workflow.execute_activity(
            apply_decision,
            args=[inp, bool(self._decision)],
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=retry,
        )
        return out["status"]
