# ADR 0005: Gate the trajectory, with this platform's safety rules, in a deterministic mode

**Status**: accepted

**Context.** A change can leave the final text intact while breaking the safety story: a risk tier edited from `high` to `low` writes the same finding without asking anyone.

**Decision.** Record golden trajectories of 25 tasks and replay them in CI. Teach the gate the platform's tools and three ordering rules (`file_finding` after `request_approval` and `run_check`; `run_check` after retrieval). The gate runs with the hash embedder and the offline report provider so that trajectories change only when the platform does.

**Consequences.** The regression described above is blocked (demonstrated in `golden/summary.json` and in the UI). Intentional behaviour changes require `python -m concord.evaluation record` and a reviewed diff of the golden file. Quality with a real model is not what this gate measures; it measures that the path and safety ordering hold.
