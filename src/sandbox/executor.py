"""validate (AST) -> run (backend) -> structured result. Denials are data the agent can read and fix."""

from dataclasses import asdict

from .astguard import validate


def execute(code: str, backend, timeout_s: float = 10.0, allowed_imports=None) -> dict:
    kw = {} if allowed_imports is None else {"allowed_imports": allowed_imports}
    viol = validate(code, **kw)
    if viol:
        return {"status": "rejected", "violations": [asdict(x) for x in viol]}
    r = backend.run(code, timeout_s=timeout_s)
    status = "timeout" if r.timed_out else "ok" if r.exit_code == 0 else "error"
    return {"status": status, **asdict(r)}
