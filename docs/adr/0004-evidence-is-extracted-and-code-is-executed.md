# ADR 0004: Evidence is extracted from text; reviewers execute code

**Status**: accepted

**Context.** An agent platform that lets a model state the legal requirement, and a reviewer that reads code and says "looks fine", can be fluent and wrong.

**Decision.** Requirements are extracted from retrieved regulation text with explicit patterns, and a rule needing several sections (audit trails need 11.10(e) and 211.180(a)) produces no claim unless all are present. The reviewer runs the generated check in the sandbox on boundary inputs and compares with an oracle derived from the brief. Claims carry their source; the coder may only cite claims that exist in the brief (enforced by the swarm's handoff validation).

**Consequences.** Adding a rule means writing its extraction pattern and a test, which is deliberately more work than prompting. Misses fail closed as `inconclusive`.
