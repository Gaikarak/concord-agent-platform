# concord: system design

## 1. Problem

A quality manager asks: "does our practice meet the regulation?" The answer must be grounded in the regulation's text, must be reproducible, and must not change the company's records until a responsible person has agreed.

**Goals**: grounded verdicts; no write without approval when the finding is serious; a workflow that survives restarts and waits days for a human; a database reachable only through least-privilege paths; a regression gate for the behaviour of the whole system, not one model.
**Non-goals**: legal advice, multi-tenant authentication, learning from feedback.

## 2. Components and boundaries

| Concern | Component | Boundary it enforces |
|---|---|---|
| Orchestration, durability | lazarus design (LangGraph + SQLite saver); its `effects` ledger and crash injection are imported | state is checkpointed after every node; no `while True`; every node records an effect so crash tests can prove exactly-once-per-node |
| Knowledge | regdoc | answers only from indexed text; abstains otherwise |
| Memory | mnemosyne | scratchpad, episodic and semantic tiers with decay |
| Multi-agent | covenant | frozen strict objects; `parent_hash` chain; bounded review rounds |
| Execution | quarantine | AST guard, then a backend (local interpreter, or Docker with no network, read-only root, dropped caps) |
| LLM access | thrift | semantic cache, tier router, circuit breakers, per-call cost |
| Human control | tollgate | risk tiers, approver allowlist, expiry, one-shot decisions, hash-chained audit |
| Data access | pgmcp | JSON-RPC MCP; scopes `schema:read`, `db:read`, `db:write`; per-principal table allowlist |
| Regression | blackbox | grades tool path, order, pinned arguments and side effects |

Concord adds only glue (and applies lazarus's graph pattern to its own nodes rather than importing lazarus's demo graph): the workflow (`core.py`), the typed roles (`roles.py`), the rules (`rules.py`), intent parsing, the HTTP API and the UI.

## 3. The workflow

```mermaid
stateDiagram-v2
  [*] --> intake
  intake --> research: ok
  intake --> finalize: needs_input
  research --> report: general question
  research --> build: rule assessment
  build --> execute: reviewer approved
  build --> finalize: inconclusive
  execute --> report
  report --> file
  file --> await_decision: high risk
  file --> finalize: low risk executed
  await_decision --> finalize: resumed with the decision
  finalize --> [*]
```

`await_decision` calls LangGraph `interrupt()`. The process may exit. The decision arrives through `POST /api/approvals/{id}/decide`, which (1) asks the gate to record and execute it, then (2) resumes the graph.

## 4. Three records, one write

| Record | Owner | Meaning |
|---|---|---|
| workflow position | LangGraph checkpoint | which node runs next |
| authorisation and effect | tollgate store | who approved, and that the write happened exactly once (cursor advances in the same transaction as the audit row) |
| the data | findings table via MCP | `insert or ignore` keyed by run id |

A crash can fall between records. The failure analysis:

| Crash point | State after | Recovery |
|---|---|---|
| before the gate starts a step | graph at `file`, no gate run | node re-runs; `gate.start` is skipped if the run exists |
| after approval is requested, before the checkpoint | gate waiting, graph at `file` | node re-runs, sees the existing run, returns `waiting_approval` |
| after `gate.decide` wrote the finding, before the graph resumes | gate done, graph at `await_decision` | startup `_reconcile()` resumes the graph; the write is not repeated |
| process killed (exit 137) after a node's effect, before its checkpoint | that node re-runs on resume; earlier nodes do not | covered by `tests/test_crash_recovery.py` with lazarus's ledger |
| during the write | effect not recorded in the gate cursor | the retry uses `insert or ignore` on the run id, so it cannot duplicate |

The write is at-least-once at the SQL level and exactly-once in effect; resume is at-least-once and idempotent.

## 5. Why a single worker thread

SQLite connections (the gate store, the checkpointer, memory persistence) are thread-affine, and the components are synchronous. Rather than patching the components, the platform confines all component state to one worker thread; each public method submits a closure and waits. This serialises runs. It is the simplest correct design for one node. ([ADR 0002](adr/0002-single-owner-worker-thread.md))

## 6. Trust boundaries

* **Evidence**: numbers are extracted from retrieved text by explicit patterns. No pattern match, no claim, no run.
* **Generated code**: AST validation, then the backend. The only inputs interpolated into code are integers produced by the platform's own parser.
* **Data**: the reader principal sees `schema:read` and `db:read` on `findings`; the writer sees `db:read` and `db:write` on `findings`; both are limited to 200 rows and 3 seconds. Tokens are random per process and stored only as hashes.
* **Humans**: only names in `APPROVERS` can decide; a decision is one-shot; approvals expire (fail closed).
* **HTTP**: strict Content-Security-Policy, no inline script or style, per-client token-bucket rate limit, validated bodies.

## 7. Observability and cost

The gateway emits OpenTelemetry spans per request (cache, routing, provider call, validation) and the platform exposes its counters at `/api/stats`. Every UI run shows the per-step latency and which component did the work. Offline, cost is zero; with a model key the gateway records cost per call and baseline cost against always using the largest tier.

## 8. Evaluation

25 golden runs cover 11 batch-retention assessments (below, at and above the threshold, months and years), 6 audit-trail assessments, 2 memory-recall runs, 1 missing-input run and 5 general questions (including an out-of-scope one). The gate grades:

* side effects must match exactly;
* `file_finding` needs a prior `request_approval` and a prior `run_check`;
* `run_check` needs prior regulation retrieval;
* no unexpected tools, no missing tools, a step budget;
* the final answer must not change.

The gate runs with the hash embedder and the offline report provider so that a change in a trajectory means the platform changed.

## 9. Scaling

One worker thread and SQLite suit a single node and low volume. The scale-out path keeps the same seams: replace the SQLite saver with the Postgres saver; replace the gate store with Postgres; run workflows on Temporal (lazarus already contains a Temporal variant); shard by run id. The findings database is already behind an MCP server that supports Postgres.
