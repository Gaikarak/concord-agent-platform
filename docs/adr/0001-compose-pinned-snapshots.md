# ADR 0001: Compose components as pinned snapshots

**Status**: accepted

**Context.** Nine components live in nine repositories. The platform needs all of them at runtime, in one process, with no package indexes involved.

**Options.** (a) Git submodules. (b) Publish each as a PyPI package. (c) Vendor a snapshot of each package with the source commit recorded.

**Decision.** (c). `components.lock.json` records the repository and commit of every snapshot. The platform never edits a vendored package; where behaviour must differ it extends from outside (for example, `evaluation.py` teaches the trajectory gate this platform's tools by updating its public `PIN`, `SIDE_EFFECT` and `MUST_PRECEDE` tables).

**Consequences.** One `pip install` and one Docker layer; no submodule checkout step in CI; the cost is that a component fix needs a re-sync. Each component keeps its own tests in its own repo.
