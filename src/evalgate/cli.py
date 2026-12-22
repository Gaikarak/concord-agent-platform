"""python -m evalgate record --agent evalgate.ref_agent:agent --out golden/trajectories.jsonl
   python -m evalgate replay --agent pkg.mod:fn --golden golden/trajectories.jsonl --report report.md
Exit code 1 if any trajectory has a hard failure or pass-rate < --min-pass."""

import argparse
import importlib
import sys

from .compare import compare
from .trajectory import Tools, Trajectory, load, save
from .world import tasks, world


def _agent(spec):
    mod, fn = spec.split(":")
    return getattr(importlib.import_module(mod), fn)


def run_one(agent, tid, task) -> Trajectory:
    tools = Tools(world())
    try:
        final = agent(task, tools)
    except Exception as e:  # crash is a trajectory outcome, not a harness crash
        final = f"<<crash: {type(e).__name__}: {e}>>"
    return Trajectory(tid, task, tools.calls, str(final))


def report(verdicts, golden) -> str:
    bad = [v for v in verdicts if not v.passed]
    soft = [v for v in verdicts if v.passed and v.soft]
    L = [
        f"## Trajectory gate: {'FAIL' if bad else 'PASS'}",
        f"{len(verdicts) - len(bad)}/{len(verdicts)} trajectories match; {len(soft)} soft warnings; mean similarity "
        f"{sum(v.similarity for v in verdicts) / max(len(verdicts), 1):.3f}",
        "",
    ]
    for v in bad[:25]:
        L.append(f"- **{v.id}** " + "; ".join(v.hard))
    if len(bad) > 25:
        L.append(f"- … and {len(bad) - 25} more")
    for v in soft[:10]:
        L.append(f"- (warn) {v.id}: " + "; ".join(v.soft))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["record", "replay"])
    ap.add_argument("--agent", required=True)
    ap.add_argument("--golden", default="golden/trajectories.jsonl")
    ap.add_argument("--out", default="golden/trajectories.jsonl")
    ap.add_argument("--report", default=None)
    ap.add_argument("--min-pass", type=float, default=1.0)
    a = ap.parse_args(argv)
    agent = _agent(a.agent)
    if a.cmd == "record":
        trajs = [run_one(agent, tid, t) for tid, t in tasks()]
        save(a.out, trajs)
        print(f"recorded {len(trajs)} trajectories -> {a.out}")
        return 0
    gold = load(a.golden)
    verdicts = [compare(g, run_one(agent, g.id, g.task)) for g in gold]
    md = report(verdicts, gold)
    print(md)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(md)
    rate = sum(v.passed for v in verdicts) / len(verdicts)
    return 0 if rate >= a.min_pass else 1


if __name__ == "__main__":
    sys.exit(main())
