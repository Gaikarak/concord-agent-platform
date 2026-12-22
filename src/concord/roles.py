"""The three swarm roles. They exchange only the typed, hash-chained artifacts from covenant-typed-swarm.

researcher: turns retrieved regulation text into cited claims.
coder:      writes a small check function whose constant comes from a claim (and cites that claim).
reviewer:   does not read the code and approve it. It RUNS it in the sandbox against boundary cases and compares the
            results with an oracle computed independently from the research brief."""

from __future__ import annotations

import re
from collections.abc import Callable

from swarm.models import Claim, CodePatch, FileChange, Issue, ResearchBrief, ReviewVerdict, Severity, Task

from .rules import RULES, extract_claims

REQUIRED_RE = re.compile(r"at least (\d+) months")


def required_months(brief: ResearchBrief) -> int:
    for c in brief.claims:
        m = REQUIRED_RE.search(c.statement)
        if m:
            return int(m.group(1))
    raise ValueError("brief has no numeric requirement")


def make_researcher(rule_id: str, passages: dict[str, str]) -> Callable[[Task], ResearchBrief]:
    rule = RULES[rule_id]

    def researcher(task: Task) -> ResearchBrief:
        claims = extract_claims(rule, passages)
        if not claims:
            raise LookupError("evidence for this rule was not found in the retrieved regulations")
        return ResearchBrief(
            parent_hash=task.digest(),
            claims=tuple(
                Claim(
                    claim_id=f"C{i}", statement=c["statement"], source=c["source"], confidence=c["confidence"]
                )
                for i, c in enumerate(claims, 1)
            ),
        )

    return researcher


CHECK_TEMPLATE = """import json

REQUIRED_MONTHS = {required}


def assess(actual_months):
    shortfall = max(0, REQUIRED_MONTHS - actual_months)
    return {{"required_months": REQUIRED_MONTHS, "actual_months": actual_months,
            "compliant": actual_months {op} REQUIRED_MONTHS, "shortfall_months": shortfall}}
"""


def make_coder(op: str = ">=") -> Callable[[ResearchBrief, ReviewVerdict | None], CodePatch]:
    """`op` exists so tests can inject a realistic off-by-one (">") and watch the reviewer catch it."""

    def coder(brief: ResearchBrief, prior: ReviewVerdict | None) -> CodePatch:
        revision = 1 if prior is None else 2
        use = op if prior is None else ">="  # the revision applies the reviewer's fix
        return CodePatch(
            parent_hash=brief.digest(),
            revision=revision,
            tests_added=4,
            files=(
                FileChange(
                    path="check.py",
                    content=CHECK_TEMPLATE.format(required=required_months(brief), op=use),
                    justified_by=tuple(c.claim_id for c in brief.claims),
                ),
            ),
        )

    return coder


def make_reviewer(run_sandbox: Callable[[str], dict]) -> Callable[[CodePatch, ResearchBrief], ReviewVerdict]:
    def reviewer(patch: CodePatch, brief: ResearchBrief) -> ReviewVerdict:
        req = required_months(brief)
        src = patch.files[0].content
        issues = []
        for actual in (0, req - 1, req, req + 1):
            res = run_sandbox(src + f"\nprint(json.dumps(assess({int(actual)})))\n")
            if res.get("status") != "ok":
                issues.append(
                    Issue(
                        severity=Severity.blocker,
                        path="check.py",
                        message=f"sandbox {res.get('status')} on actual_months={actual}",
                    )
                )
                continue
            import json

            got = json.loads(res["stdout"].strip().splitlines()[-1])
            if got["compliant"] != (actual >= req):
                issues.append(
                    Issue(
                        severity=Severity.blocker,
                        path="check.py",
                        message=f"wrong verdict at {actual} months (required {req}): got {got['compliant']}, "
                        f"expected {actual >= req} (boundary check)",
                    )
                )
        return ReviewVerdict(parent_hash=patch.digest(), approved=not issues, issues=tuple(issues))

    return reviewer
