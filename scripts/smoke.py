"""End-to-end smoke test over HTTP, against any running instance (local or the live demo).

    python scripts/smoke.py https://concord-agent-platform.onrender.com

Walks one complete compliance assessment and prints a transcript. Exits non-zero if any step deviates:
a non-compliant answer must pause for approval, an unauthorised approver must be refused, the approved decision must
file exactly one finding, a replayed decision must be refused, and the audit chain must verify.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
TASK = "Our batch records are kept for 6 months after expiry. Are we compliant?"
APPROVER = "demo-reviewer"
steps: list[tuple[bool, str]] = []


def call(method: str, path: str, body: dict | None = None, timeout: int = 90):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(ok: bool, text: str) -> None:
    steps.append((ok, text))
    print(("PASS  " if ok else "FAIL  ") + text)


def main() -> int:
    print(f"# concord smoke test against {BASE}\n# {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}\n")
    code, h = call("GET", "/health", timeout=120)  # a sleeping free-tier instance needs ~50 s to wake
    check(code == 200 and h.get("status") == "ok", f"GET /health -> {code} {h}")

    code, run = call("POST", "/api/runs", {"text": TASK})
    check(
        code == 200 and run.get("waiting_on") == ["await_decision"],
        f"POST /api/runs -> paused at {run.get('waiting_on')} ({run.get('status')})",
    )
    res = run.get("result") or {}
    check(
        res.get("compliant") is False,
        f"assessment: {run.get('report')}",
    )
    check(
        bool(run.get("evidence_sections")), f"evidence cited from the corpus: {run.get('evidence_sections')}"
    )
    sw = run.get("swarm") or {}
    check(
        bool(sw.get("trail")),
        f"typed swarm: {len(sw.get('trail') or [])} hash-chained hand-offs in {sw.get('rounds')} round(s)",
    )

    _, findings0 = call("GET", "/api/findings")
    aid = (run.get("approval") or {}).get("approval_id")
    check(bool(aid), f"approval requested: {aid}")
    check(
        len(call("GET", "/api/findings")[1]) == len(findings0),
        "nothing written to the findings table while the run is paused",
    )

    code, err = call("POST", f"/api/approvals/{aid}/decide", {"user": "intern", "approve": True})
    check(code == 403, f"unauthorised approver 'intern' -> {code} {err.get('detail')}")

    code, done = call("POST", f"/api/approvals/{aid}/decide", {"user": APPROVER, "approve": True})
    check(
        code == 200 and done.get("status") == "finding_filed",
        f"approver '{APPROVER}' approves -> {code} status={done.get('status')}",
    )

    _, findings1 = call("GET", "/api/findings")
    check(
        len(findings1) == len(findings0) + 1,
        f"exactly one finding filed ({len(findings0)} -> {len(findings1)})",
    )

    code, err = call("POST", f"/api/approvals/{aid}/decide", {"user": APPROVER, "approve": True})
    check(code == 409, f"replayed decision -> {code} {err.get('detail')}")
    check(len(call("GET", "/api/findings")[1]) == len(findings1), "replay wrote nothing")

    _, audit = call("GET", "/api/audit")
    check(
        audit.get("chain_valid") is True,
        f"audit hash chain verifies: {audit.get('chain_valid')} ({len(audit.get('entries', []))} entries)",
    )

    code, ev = call("GET", "/api/eval")
    check(
        code == 200 and ev.get("matched") == ev.get("tasks"),
        f"golden trajectories replayed by the server: {ev.get('matched')}/{ev.get('tasks')} match",
    )

    bad = [t for ok, t in steps if not ok]
    print(f"\n{len(steps) - len(bad)}/{len(steps)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
