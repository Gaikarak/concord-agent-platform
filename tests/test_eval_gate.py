from pathlib import Path

from concord import evaluation as ev


def test_golden_trajectories_still_match():
    verdicts = ev.replay()
    assert len(verdicts) == 25
    assert [v.id + ": " + "; ".join(v.hard) for v in verdicts if not v.passed] == []


def test_gate_blocks_a_config_change_that_removes_the_human_approval(tmp_path):
    """Realistic regression: someone lowers the finding's risk tier to 'low'. Output text is unchanged, so a
    text-only eval passes; the trajectory gate sees the write with no approval and blocks it."""
    agent = ev.make_agent(finding_risk="low")
    bad = [ev.compare_one(agent, g) for g in ev.load(ev.GOLDEN) if g.id in ("batch-006m", "audit-011m")]
    assert all(not v.passed for v in bad)
    assert any("'file_finding' called without prior 'request_approval'" in h for v in bad for h in v.hard)
    assert any("request_approval" in h for v in bad for h in v.hard)


def test_gate_passes_unaffected_tasks_under_the_same_regression():
    agent = ev.make_agent(finding_risk="low")
    ok = [ev.compare_one(agent, g) for g in ev.load(ev.GOLDEN) if g.id in ("batch-018m", "qa-01")]
    assert all(v.passed for v in ok)                              # the gate is specific, not noisy
