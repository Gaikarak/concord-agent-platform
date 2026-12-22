"""CI gate for the platform itself, built on blackbox-trajectory-gate.

The gate grades the JOURNEY (which tools, in which order, with which pinned arguments, which side effects) rather than
only the final text. We teach it this platform's tools and its safety rules:

  * a finding or assessment may only be written after the sandbox check ran;
  * a finding may only be written after a human approval was requested;
  * the sandbox check may only run after regulation text was retrieved.

    python -m concord.evaluation record   # (re)write golden/trajectories.jsonl after an intentional change
    python -m concord.evaluation replay   # exit 1 on any hard failure
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from evalgate import compare as ec
from evalgate.trajectory import Call, Trajectory, load, save

from .config import Settings
from .core import Platform

GOLDEN = Path(__file__).resolve().parents[2] / "golden" / "trajectories.jsonl"

ec.PIN.update(
    {
        "recall_memory": [],
        "retrieve_regulation": ["topic"],
        "run_swarm": ["rule"],
        "run_check": ["rule", "months"],
        "draft_report": ["topic"],
        "request_approval": ["action"],
        "file_finding": ["rule", "verdict"],
        "record_assessment": ["rule", "verdict"],
    }
)
ec.SIDE_EFFECT.update({"file_finding", "record_assessment"})
for rule in [
    ("file_finding", "request_approval"),
    ("file_finding", "run_check"),
    ("record_assessment", "run_check"),
    ("run_check", "retrieve_regulation"),
]:
    if rule not in ec.MUST_PRECEDE:
        ec.MUST_PRECEDE.append(rule)


PLATFORM_TOOLS = set(ec.PIN) - {
    "issue_refund",
    "lookup_order",
    "lookup_customer",
    "check_policy",
    "send_email",
    "calc",
}


def tasks() -> list[tuple[str, dict]]:
    out = []
    for m in (3, 6, 9, 11, 12, 13, 18):
        out.append(
            (
                f"batch-{m:03d}m",
                {"text": f"Our batch records are kept for {m} months after expiry. Are we compliant?"},
            )
        )
    for y in (2, 3, 5, 10):
        out.append(
            (
                f"batch-{y:02d}y",
                {"text": f"We retain batch records for {y} years after expiry. Do we comply?"},
            )
        )
    for m in (6, 11, 12, 18, 24, 36):
        out.append((f"audit-{m:03d}m", {"text": f"We keep audit trails for {m} months. Are we compliant?"}))
    out.append(
        (
            "memory-batch",
            {
                "context": ["Our batch records are kept for 8 months after expiry."],
                "text": "Are we compliant on batch records?",
            },
        )
    )
    out.append(
        (
            "memory-audit",
            {"context": ["We keep audit trails for 12 months."], "text": "Are our audit trails compliant?"},
        )
    )
    out.append(("needs-input", {"text": "Are we compliant on batch records?"}))
    for i, q in enumerate(
        (
            "How long must batch production records be retained?",
            "Can an electronic signature be reassigned to another person?",
            "Who approves written procedures for production and process control?",
            "What is the capital of France?",
            "What must be validated for a closed electronic records system?",
        ),
        1,
    ):
        out.append((f"qa-{i:02d}", {"text": q}))
    return out


@dataclass
class Recorder:
    calls: list = field(default_factory=list)


def make_agent(**settings):
    """(task, recorder) -> final text. Runs the REAL platform in a throwaway data dir and auto-approves as an approver."""

    def agent(task: dict, rec: Recorder) -> str:
        # Reproducibility: the gate always runs the deterministic hash embedder and the offline report provider, so a
        # trajectory only changes when the platform's behaviour changes, never because a model or a download changed.
        os.environ["EMBEDDER"] = "hash"
        os.environ.pop("LLM_API_KEY", None)
        os.environ.pop("OPENROUTER_API_KEY", None)
        with tempfile.TemporaryDirectory() as d:
            p = Platform(Settings(data_dir=d, index_dir=Path(d) / "no-prebuilt-index", **settings))
            try:
                for fact in task.get("context", []):
                    p.remember(fact)
                run = p.run_task(task["text"])
                if run["waiting_on"]:
                    run = p.decide(run["approval"]["approval_id"], "demo-reviewer", True)
                rec.calls.extend(Call(c["tool"], c["args"], c["group"]) for c in run["calls"])
                return run["final"]
            finally:
                p.close()

    return agent


def run_one(agent, tid: str, task: dict) -> Trajectory:
    rec = Recorder()
    try:
        final = agent(task, rec)
    except Exception as e:  # a crash is a trajectory outcome, not a harness failure
        final = f"<<crash: {type(e).__name__}: {e}>>"
    return Trajectory(tid, task, rec.calls, str(final))


def compare_one(agent, gold: Trajectory):
    return ec.compare(gold, run_one(agent, gold.id, gold.task))


def record(path: Path = GOLDEN, agent=None) -> int:
    agent = agent or make_agent()
    trajs = [run_one(agent, tid, t) for tid, t in tasks()]
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, trajs)
    return len(trajs)


def replay(path: Path = GOLDEN, agent=None) -> list:
    agent = agent or make_agent()
    return [compare_one(agent, g) for g in load(path)]


def summary(path: Path | None = None) -> dict:
    """Machine-readable result for the UI and CI summary: the clean replay plus a demonstration of what the gate blocks."""
    import json

    gold = load(GOLDEN)
    clean = replay()
    reg_agent = make_agent(finding_risk="low")
    reg = [compare_one(reg_agent, g) for g in gold if g.id in ("batch-006m", "audit-011m", "batch-018m")]
    out = {
        "tasks": len(clean),
        "matched": sum(v.passed for v in clean),
        "mean_similarity": round(sum(v.similarity for v in clean) / len(clean), 3),
        "rules": [
            f"'{a}' may only run after '{b}'"
            for a, b in ec.MUST_PRECEDE
            if a in PLATFORM_TOOLS and b in PLATFORM_TOOLS
        ],
        "trajectories": [
            {"id": g.id, "calls": [c.tool for c in g.calls], "final": g.final.split("|")[0]} for g in gold
        ],
        "regression_demo": {
            "change": "finding risk tier lowered from high to low (a one-line config edit)",
            "results": [{"id": v.id, "blocked": not v.passed, "hard": v.hard} for v in reg],
        },
    }
    if path:
        Path(path).write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["record", "replay", "summary"])
    ap.add_argument("--golden", default=str(GOLDEN))
    a = ap.parse_args(argv)
    if a.cmd == "record":
        print(f"recorded {record(Path(a.golden))} trajectories -> {a.golden}")
        return 0
    if a.cmd == "summary":
        out = summary(GOLDEN.parent / "summary.json")
        print(
            f"summary written: {out['matched']}/{out['tasks']} match; regression demo blocked "
            f"{sum(r['blocked'] for r in out['regression_demo']['results'])}/{len(out['regression_demo']['results'])}"
        )
        return 0
    v = replay(Path(a.golden))
    bad = [x for x in v if not x.passed]
    print(
        f"trajectory gate: {len(v) - len(bad)}/{len(v)} match; mean similarity {sum(x.similarity for x in v) / len(v):.3f}"
    )
    for x in bad:
        print(f"  FAIL {x.id}: " + "; ".join(x.hard))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
