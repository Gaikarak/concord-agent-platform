# concord

[![CI](https://github.com/Gaikarak/concord-agent-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/Gaikarak/concord-agent-platform/actions/workflows/ci.yml)

**An agent platform where nothing risky happens without a person, and nothing is trusted without evidence.**

**Live demo: https://concord-agent-platform.onrender.com** (free tier: the first visit after idle takes about 50 seconds to wake)

Concord assesses whether a company's practice meets an FDA regulation. You describe your practice in plain language ("our batch records are kept for 6 months after expiry"). The platform finds the rule in the regulation text, has one agent write a check, has another agent run that check in a sandbox and review it, executes it on your numbers, and then stops. A finding is written to the database only after a named approver says yes. Every step is recorded in a hash-chained audit log.

It is built by composing nine components that were each built, tested and published separately. Concord is what turns them from nine repositories into one product.

![A request has travelled through five components and stopped at the approval gate, waiting for a person](docs/demo-run.jpg)

The scene is the platform itself. A request travels the arch from one component to the next and stops at the gate. The bar lifts only when a person approves, and only then does anything reach the database.

![After approval the gate opens and the finding is written to the database](docs/demo-filed.jpg)

## One request, nine components

```mermaid
flowchart TD
  U([request]) --> I
  subgraph WF["lazarus-durable-agents: durable workflow, checkpointed after every node"]
    I["intake<br/>mnemosyne-agent-memory<br/>recall earlier facts"] --> R["research<br/>regdoc-rag<br/>retrieve the clause"]
    R --> B["build<br/>covenant-typed-swarm<br/>researcher, coder, reviewer"]
    B -. "reviewer runs the code" .-> S
    B --> X["execute<br/>quarantine-code-sandbox"]
    S[(quarantine-code-sandbox)]
    X --> P["report<br/>thrift-llm-gateway<br/>cache, tiers, cost"]
    P --> F{"file<br/>tollgate-approval-gate"}
    F -- "compliant: low risk" --> W
    F -- "non-compliant: high risk" --> H(["waits for a person<br/>(hours or days)"])
    H -- approved --> W["write via pgmcp-raw<br/>scoped MCP principal + SQL guard"]
    H -- rejected --> Z([nothing written])
  end
  G["blackbox-trajectory-gate<br/>replays 25 golden runs in CI"] -.-> WF
```

| Component | Role in the platform | Repo |
|---|---|---|
| lazarus-durable-agents | The durable-workflow design (LangGraph, SQLite checkpoints, `interrupt` for human decisions) and its crash-injection ledger, which the crash-recovery test uses | [repo](https://github.com/Gaikarak/lazarus-durable-agents) |
| regdoc-rag | Retrieves the regulation text each rule is grounded in | [repo](https://github.com/Gaikarak/regdoc-rag) |
| mnemosyne-agent-memory | Remembers facts you stated earlier, so a follow-up needs no repeated number | [repo](https://github.com/Gaikarak/mnemosyne-agent-memory) |
| covenant-typed-swarm | Researcher, coder and reviewer exchange frozen, hash-chained typed objects | [repo](https://github.com/Gaikarak/covenant-typed-swarm) |
| quarantine-code-sandbox | Validates and runs generated code | [repo](https://github.com/Gaikarak/quarantine-code-sandbox) |
| thrift-llm-gateway | Every model call goes through it: cache, tier routing, failover, cost | [repo](https://github.com/Gaikarak/thrift-llm-gateway) |
| tollgate-approval-gate | Holds high-risk writes for an approver; tamper-evident audit log | [repo](https://github.com/Gaikarak/tollgate-approval-gate) |
| pgmcp-raw | The only path to the findings database: scoped principals, SQL guard | [repo](https://github.com/Gaikarak/pgmcp-raw) |
| blackbox-trajectory-gate | Replays recorded runs of this workflow in CI and blocks path regressions | [repo](https://github.com/Gaikarak/blackbox-trajectory-gate) |

`components.lock.json` records the exact commit of each component that this platform pins.

## What makes it more than a demo

* **Numbers come from the regulation, not from a model.** The 12-month requirement is extracted from the retrieved text of 21 CFR 211.180(a). If the passage is not in the evidence, the run stops as inconclusive instead of guessing.
* **The reviewer runs the code.** It executes the generated check in the sandbox on boundary cases (0, required minus 1, required, required plus 1) and compares with an oracle computed from the research brief. A coder that writes `>` instead of `>=` is caught and corrected in round two (tested).
* **A person gates the write, and the gate survives crashes.** The decision, the write and the workflow position are three separate records. If the process dies between the human's click and the workflow resuming, startup reconciliation completes the resume, and the finding is still written exactly once. A test also kills the whole process (exit code 137) mid-run and checks that a fresh process resumes without repeating completed steps.
* **The database is behind two least-privilege MCP principals.** The reader cannot call `execute`. The writer cannot touch any table except `findings`.
* **The regression gate grades the path.** Lowering the finding's risk tier from `high` to `low` leaves the report text identical, so a text-only eval passes. The trajectory gate sees a write with no approval request and blocks it.

![the trajectory gate blocking a one-line config change](docs/demo-gate.jpg)

## Run it

```bash
pip install -r requirements-dev.txt
python scripts/build_index.py                          # indexes 21 CFR Parts 11, 210, 211 into src/data/index
cd src && uvicorn concord.api:app_factory --factory --port 8000     # UI at http://localhost:8000
python -m pytest -q                                    # 22 tests, including a real process kill and the golden-trajectory replay
PYTHONPATH=src python -m concord.evaluation replay     # the CI gate on its own
```

Real embeddings: `pip install -r requirements-fast.txt` and `EMBEDDER=fast`. A real model for the report: set `OPENROUTER_API_KEY` (or `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`). The provider chain keeps the deterministic report provider as failover. For container isolation of generated code, set `SANDBOX_BACKEND=docker`.

## Deploy on Render (free tier)

Connect this repo as a Blueprint; [render.yaml](render.yaml) and the [Dockerfile](Dockerfile) do the rest. The index is built at image build time. No secret is stored in git or the image.

## What broke while building it

* **Recording the golden runs exposed a resource leak.** Most of the first 25 recordings ended in a Windows file-lock error instead of a result, because a connection was never closed and the temporary database could not be deleted. The fix is in `Platform.close()` and the schema migration; the goldens were re-recorded.
* **Retrieval returned half a clause.** The audit-trail rule needs a sentence that sat in the second chunk of § 11.10, which the top-six results did not include. The platform now opens the whole section once any of its chunks is retrieved.
* **The intent parser sent questions to the compliance path.** "How long must records be kept for 12 months batch" was assessed as a practice. Assessments now require first-person wording or the word "compliant"; general questions are answered from the regulations.
* **SQLite objects are bound to the thread that made them.** The approval gate's store failed under a web server's thread pool. All component state now lives on a single worker thread and every public method hops onto it. ([ADR 0002](docs/adr/0002-single-owner-worker-thread.md))

## Documentation

[System design](docs/ARCHITECTURE.md) · [Decision records](docs/adr)

## Evidence

CI runs on every push: lint and format check, the 24 tests (workflow, approval, crash recovery with a real process kill, MCP boundary, API), the golden trajectory replay, a check that the vendored components are identical to their pins, and an end-to-end smoke test against a running server.

- [Recorded local test run](docs/proof/test-run.txt) with the environment header.
- `python scripts/components.py verify` downloads each pinned commit from GitHub and compares every vendored file byte for byte; `python scripts/components.py update` is the only supported way to move a pin.
- `python scripts/smoke.py <url>` walks one full assessment over HTTP (pause for approval, unauthorised approver refused, one finding filed, replay refused, audit chain verified, 25/25 golden trajectories). Its output on every CI run is in the job summary.
- Checkpoints are written synchronously (`durability="sync"`): LangGraph's asynchronous default can lose the last finished step on a hard kill, which would break the resume guarantee.
- [Smoke test recorded against the live deployment](docs/proof/live-demo-smoke.txt): 14/14 checks on https://concord-agent-platform.onrender.com.

<a href="https://github.com/Gaikarak"><img src="docs/signature.svg" alt="Designed and developed by Ak" width="260"></a>
