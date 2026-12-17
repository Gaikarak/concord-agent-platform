# ADR 0002: All component state lives on one worker thread

**Status**: accepted

**Context.** The approval gate's store, the checkpointer and the memory file are synchronous and use SQLite, whose connections are bound to the creating thread. Under a web server's thread pool the gate raised "objects created in a thread can only be used in that same thread".

**Decision.** `Platform` owns a one-thread executor. Components are built on it, and every public method submits a closure and waits for the result. Tests and HTTP handlers use the same entry points.

**Consequences.** Correct by construction; runs are serialised. Throughput is bounded by one workflow at a time, which is acceptable for a single node and is the first thing to change when scaling (see the scaling section of the system design).
