# Security policy

Please report vulnerabilities privately through GitHub: **Security -> Report a vulnerability** on this repository. Do not open a public issue for them.

Running this project:

- Nine components are vendored at pinned commits (`components.lock.json`); `scripts/components.py verify` checks that the vendored files are byte-identical to those commits, and CI runs it. Tokens (`LLM_API_KEY`, `MCP_TOKEN`, `GITHUB_TOKEN`) are read from the environment; never commit them. Risky actions go through the approval gate and are written to a hash-chained audit log. The public demo runs on a free tier, so do not submit private data to it.
- Secrets (API keys, tokens) belong in environment variables, never in the repository. CodeQL and Dependabot are enabled on this repository.
