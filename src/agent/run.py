"""CLI used by tests and humans.  python -m agent.run start|resume --db x --thread t"""

import argparse
import json

from langgraph.types import Command

from .graph import DURABILITY, build_graph, initial_state


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["start", "resume", "decide"])
    ap.add_argument("--db", required=True)
    ap.add_argument("--thread", required=True)
    ap.add_argument("--goal", default="demo")
    ap.add_argument("--approve", default="true")
    a = ap.parse_args()
    graph, conn = build_graph(a.db)
    cfg = {"configurable": {"thread_id": a.thread}}
    if a.cmd == "start":
        graph.invoke(initial_state(a.goal), cfg, durability=DURABILITY)
    elif a.cmd == "resume":
        graph.invoke(None, cfg, durability=DURABILITY)  # continue from last checkpoint
    else:
        graph.invoke(Command(resume=a.approve == "true"), cfg, durability=DURABILITY)
    snap = graph.get_state(cfg)
    print(
        json.dumps(
            {
                "next": list(snap.next),
                "status": snap.values.get("status"),
                "attempt": snap.values.get("attempt"),
            }
        )
    )
    conn.close()


if __name__ == "__main__":
    main()
