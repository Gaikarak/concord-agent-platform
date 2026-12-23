# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

- New interface: a dark, live 3D view built with three.js, in the look shared with [relapse](https://github.com/Gaikarak/relapse). The library and font are served from this origin, so the content security policy stays strict.
- Responses are compressed, and vendored files are cached for a week.
- The scene follows the request through the components and stops at the gate. Approve and reject sit next to the finding.
- 24 tests.

## [0.1.0]

- Platform composing nine pinned components into one durable, approval-gated agent, with a live demo.
- `scripts/components.py verify|update` checks and refreshes the vendored components; all nine pins moved to the latest component commits.
- `scripts/smoke.py`: end-to-end HTTP smoke test (14 checks) run in CI against uvicorn and recorded against the live deployment (14/14).
- Checkpoints are written synchronously (`durability="sync"`) at every graph invoke, so a hard kill cannot lose the last finished step.
- Gate error to HTTP status mapping is a tested table; 23 tests.
- Dependabot, CodeQL, security policy, contributing guide, templates and pre-commit added.
