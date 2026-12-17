# ADR 0003: A human decision is a workflow interrupt plus a gate record

**Status**: accepted

**Context.** Two components could own "wait for a person": the workflow engine (`interrupt()`) and the approval gate. Using only the workflow's interrupt gives no approver allowlist, expiry or audit trail. Using only the gate gives no resumable workflow position.

**Decision.** Use both, with distinct jobs. The gate decides who may approve, when it expires, and performs the write exactly once with a hash-chained audit row. The workflow's interrupt only remembers where to continue. The HTTP handler does gate first, then resume. Startup runs a reconciliation: any run suspended at `await_decision` whose gate run is no longer waiting is resumed.

**Consequences.** There are three records to keep consistent. The crash table in the system design lists each cut point and its recovery; tests cover the restart case, the decided-but-not-resumed case and a real process kill.
