import json
import sqlite3

import pytest

from gate.engine import GateError
from mcp_pg.auth import hash_token  # noqa: F401  (import check: component is on the path)

BATCH_6 = "Our batch records are kept for 6 months after expiry. Are we compliant?"


def tools(run):
    return [c["tool"] for c in run["calls"]]


def test_noncompliant_run_pauses_for_approval_then_files_finding(make):
    p = make()
    r = p.run_task(BATCH_6)
    assert r["waiting_on"] == ["await_decision"] and r["status"] != "finding_filed"
    assert p.findings() == []                                   # nothing written before a human approves
    assert [e["component"] for e in r["events"]] == ["mnemosyne", "regdoc", "covenant", "quarantine", "thrift", "tollgate"]
    done = p.decide(r["approval"]["approval_id"], "demo-reviewer", True)
    assert done["status"] == "finding_filed" and tools(done)[-2:] == ["request_approval", "file_finding"]
    f = p.findings()
    assert len(f) == 1 and f[0]["status"] == "open" and f[0]["required_months"] == 12 and f[0]["actual_months"] == 6


def test_compliant_run_records_assessment_without_approval(make):
    r = make().run_task("We retain batch records for 2 years after expiry. Do we comply?")
    assert r["status"] == "recorded" and r["waiting_on"] == [] and "record_assessment" in tools(r) and "request_approval" not in tools(r)


def test_rejection_writes_nothing(make):
    p = make()
    r = p.run_task(BATCH_6)
    out = p.decide(r["approval"]["approval_id"], "demo-reviewer", False)
    assert out["status"] == "finding_rejected" and p.findings() == []


def test_unauthorised_approver_and_double_decision_are_refused(make):
    p = make()
    r = p.run_task(BATCH_6)
    aid = r["approval"]["approval_id"]
    with pytest.raises(GateError, match="not an authorised approver"):
        p.decide(aid, "intern", True)
    assert p.findings() == []
    p.decide(aid, "demo-reviewer", True)
    with pytest.raises(GateError, match="already"):
        p.decide(aid, "demo-reviewer", True)
    assert len(p.findings()) == 1                                # a replayed approval cannot write twice


def test_audit_chain_verifies_and_detects_tampering(make, tmp_path):
    p = make()
    r = p.run_task(BATCH_6)
    p.decide(r["approval"]["approval_id"], "demo-reviewer", True)
    assert p.audit()["chain_valid"] is True
    p.close()
    with sqlite3.connect(tmp_path / "data" / "gate.db") as c:   # an attacker edits history
        c.execute("update audit set actor='nobody' where event='approved'")
    p2 = make()
    a = p2.audit()
    assert a["chain_valid"] is False and a["first_bad_seq"] is not None


def test_pending_approval_survives_process_restart(make, tmp_path):
    p = make()
    r = p.run_task(BATCH_6)
    aid = r["approval"]["approval_id"]
    p.close()                                                    # process "dies" with the run paused
    p2 = make()
    assert [a["approval_id"] for a in p2.approvals()] == [aid]
    assert p2.get_run(r["run_id"])["waiting_on"] == ["await_decision"]
    done = p2.decide(aid, "demo-reviewer", True)
    assert done["status"] == "finding_filed" and len(p2.findings()) == 1


def test_crash_between_decision_and_resume_is_reconciled(make):
    p = make()
    r = p.run_task(BATCH_6)
    # Simulate the worst moment: the gate recorded the human's decision and wrote the finding, then the process died
    # before the workflow was resumed.
    p._on_worker(lambda: p.gate.decide(r["approval"]["approval_id"], "demo-reviewer", True))
    assert p.get_run(r["run_id"])["waiting_on"] == ["await_decision"]
    p.close()
    p2 = make()                                                  # startup reconciliation finishes the resume
    v = p2.get_run(r["run_id"])
    assert v["waiting_on"] == [] and v["status"] == "finding_filed" and len(p2.findings()) == 1


def test_memory_fills_in_a_missing_number_across_runs(make):
    p = make()
    first = p.run_task("We keep audit trails for 24 months. Are we compliant?")
    assert first["status"] == "recorded"
    follow = p.run_task("Are our audit trails compliant?")
    assert follow["intent"]["source"] == "recalled from memory" and follow["result"]["actual_months"] == 24


def test_missing_number_with_no_memory_asks_the_user(make):
    r = make().run_task("Are we compliant on batch records?")
    assert r["status"] == "needs_input" and r["calls"] and tools(r) == ["recall_memory"]


def test_general_question_is_answered_from_the_regulations_and_writes_nothing(make):
    p = make()
    r = p.run_task("How long must batch production records be retained?")
    assert r["status"] == "answered" and "run_check" not in tools(r) and p.findings() == []
    off = p.run_task("What is the capital of France?")
    assert "do not cover" in off["report"]


def test_reviewer_catches_an_off_by_one_and_the_revision_fixes_it(make):
    p = make(coder_op=">")                                       # coder writes `actual > required`: wrong at the boundary
    r = p.run_task("We retain batch records for 12 months after expiry. Are we compliant?")
    assert r["swarm"]["rounds"] == 2 and r["status"] == "recorded"   # exactly 12 months IS compliant
    assert len(r["swarm"]["trail"]) == 6                         # task, brief, patch1, verdict1, patch2, verdict2


def test_findings_database_is_reachable_only_through_scoped_mcp_principals(make):
    from concord.mcp_client import McpError
    p = make()
    assert p.stats()["mcp_tools"]["reader"] == ["list_tables", "describe_table", "query"]
    with pytest.raises(McpError, match="missing scope"):
        p.reader.call("execute", sql="delete from findings where 1=1")
    with pytest.raises(McpError, match="not permitted"):
        p.writer.call("execute", sql="insert into audit values (1)")


def test_identical_report_is_served_from_the_gateway_cache(make):
    p = make()
    a = p.run_task(BATCH_6)
    b = p.run_task("Our batch records are kept for 6 months after expiry. Are we compliant?")
    assert a["llm"]["tier"] == "small" and b["llm"]["tier"] == "cache"
    s = p.stats()["gateway"]
    assert s["cache_hits"] == 1 and s["cost_usd"] > 0


def test_input_bounds(make):
    with pytest.raises(ValueError):
        make().run_task("hi")
