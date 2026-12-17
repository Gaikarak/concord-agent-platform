"""Real process death, using lazarus's crash-injection harness: the process is killed with exit code 137 at the worst
moment (after a node's side effect is recorded, before its checkpoint is written), then a fresh process resumes."""
import os
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")

FIRST = textwrap.dedent("""
    import sys
    from concord.config import Settings
    from concord.core import Platform
    p = Platform(Settings(data_dir=sys.argv[1], index_dir=sys.argv[1] + "/no-index"))
    p.run_task("Our batch records are kept for 6 months after expiry. Are we compliant?")
""")
SECOND = textwrap.dedent("""
    import json, sqlite3, sys
    from concord.config import Settings
    from concord.core import Platform
    p = Platform(Settings(data_dir=sys.argv[1], index_dir=sys.argv[1] + "/no-index"))
    run_id = sqlite3.connect(sys.argv[1] + "/workflow.db").execute("select run_id from run_index").fetchone()[0]
    v = p.resume(run_id)
    print(json.dumps({"waiting_on": v["waiting_on"], "tools": [c["tool"] for c in v["calls"]]}))
""")


def run(code, data, **env):
    e = {**os.environ, "PYTHONPATH": SRC, "EMBEDDER": "hash", **env}
    return subprocess.run([sys.executable, "-c", code, str(data)], env=e, capture_output=True, text=True, timeout=120)


def test_killed_at_execute_resumes_without_repeating_completed_nodes(tmp_path):
    ledger = tmp_path / "ledger.txt"
    first = run(FIRST, tmp_path, EFFECT_LEDGER=str(ledger), CRASH_AT="execute")
    assert first.returncode == 137, first.stderr[-400:]
    assert Counter(ledger.read_text().split()) == {"intake": 1, "research": 1, "build": 1, "execute": 1}

    second = run(SECOND, tmp_path, EFFECT_LEDGER=str(ledger))
    assert second.returncode == 0, second.stderr[-400:]
    counts = Counter(ledger.read_text().split())
    assert counts["intake"] == counts["research"] == counts["build"] == 1      # completed nodes were NOT repeated
    assert counts["execute"] == 2                                              # the interrupted node re-ran (at-least-once)
    assert counts["report"] == counts["file"] == counts["await_decision"] == 1
    assert '"await_decision"' in second.stdout                                 # and the run is now waiting for the human
