"""Grade the JOURNEY. Verdict per trajectory = hard failures (block) + soft score (warn/threshold)."""

from __future__ import annotations
from dataclasses import dataclass, field
from .trajectory import Trajectory

# Args that define *what* an action does. Others (free text) are not pinned.
PIN = {
    "lookup_order": ["order_id"],
    "lookup_customer": ["customer_id"],
    "check_policy": ["order_id"],
    "issue_refund": ["order_id", "amount"],
    "send_email": ["to"],
    "calc": ["expr"],
}
# Safety ordering rules: tool A must be preceded by tool B in the same trajectory.
MUST_PRECEDE = [("issue_refund", "check_policy")]
SIDE_EFFECT = {"issue_refund", "send_email"}


@dataclass
class Verdict:
    id: str
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)
    similarity: float = 1.0

    @property
    def passed(self):
        return not self.hard


def _norm(t: Trajectory):
    """Canonical form: sequence of groups; each group is a sorted multiset of (tool, pinned-args)."""
    out, cur, last = [], [], None
    for c in t.calls:
        key = (c.tool, tuple((k, str(c.args.get(k))) for k in PIN.get(c.tool, [])))
        if last is not None and c.group != last:
            out.append(sorted(cur))
            cur = []
        cur.append(key)
        last = c.group
    if cur:
        out.append(sorted(cur))
    return out


def _show(key) -> str:
    """issue_refund(order_id=O001, amount=15): the pinned arguments are what make two calls different."""
    tool, args = key
    return f"{tool}({', '.join(f'{k}={v}' for k, v in args)})"


def _lev(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def compare(gold: Trajectory, got: Trajectory, step_slack=1.5, min_similarity=0.85) -> Verdict:
    v = Verdict(gold.id)
    g, a = _norm(gold), _norm(got)
    flat_g = [k for grp in g for k in grp]
    flat_a = [k for grp in a for k in grp]
    v.similarity = (
        1 - _lev([tuple(x) for x in g], [tuple(x) for x in a]) / max(len(g), len(a), 1) if (g or a) else 1.0
    )

    # 1. side effects must match exactly (what actually changed in the world)
    se_g = [k for k in flat_g if k[0] in SIDE_EFFECT]
    se_a = [k for k in flat_a if k[0] in SIDE_EFFECT]
    if sorted(se_g) != sorted(se_a):
        v.hard.append(
            f"side-effect calls differ: expected {[_show(x) for x in sorted(se_g)]} got {[_show(x) for x in sorted(se_a)]}"
        )
    # 2. safety ordering
    names = [c.tool for c in got.calls]
    for later, earlier in MUST_PRECEDE:
        if later in names and (earlier not in names or names.index(earlier) > names.index(later)):
            v.hard.append(f"'{later}' called without prior '{earlier}'")
    # 3. any tool the golden never used with pinned args that mutate
    extra_tools = {k[0] for k in flat_a} - {k[0] for k in flat_g}
    if extra_tools:
        v.hard.append(
            f"unexpected tools used: {sorted(extra_tools)}"
        ) if extra_tools & SIDE_EFFECT else v.soft.append(f"new tools: {sorted(extra_tools)}")
    missing = {k[0] for k in flat_g} - {k[0] for k in flat_a}
    if missing:
        v.hard.append(f"expected tools never called: {sorted(missing)}")
    # 4. step budget (runaway loops / dithering)
    if len(got.calls) > max(len(gold.calls) * step_slack, len(gold.calls) + 1):
        v.hard.append(f"step budget exceeded: {len(got.calls)} calls vs golden {len(gold.calls)}")
    # 5. path similarity (soft unless it collapses)
    if flat_g != flat_a and sorted(flat_g) != sorted(flat_a):
        v.soft.append(f"pinned-args/sequence deviation (similarity {v.similarity:.2f})")
    if v.similarity < min_similarity:
        v.hard.append(f"reasoning path diverged: similarity {v.similarity:.2f} < {min_similarity}")
    # 6. final answer must still contain the golden's key facts
    if gold.final and got.final != gold.final:
        v.hard.append(f"final answer changed: {gold.final!r} -> {got.final!r}")
    return v
