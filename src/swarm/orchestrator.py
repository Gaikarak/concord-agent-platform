"""Orchestrator: validates every handoff and refuses drift. Bounded loops only."""

from __future__ import annotations

from collections.abc import Callable

from pydantic import ValidationError

from .models import CodePatch, Outcome, ResearchBrief, ReviewVerdict, Task


class HandoffError(Exception):
    """A boundary contract was violated. Fail loud; never 'hope' the next agent copes."""


def _coerce(model, value, who: str):
    if isinstance(value, model):
        return value
    if isinstance(value, (str, bytes)):
        raise HandoffError(f"{who}: raw text is not a valid handoff (expected {model.__name__})")
    try:
        return model.model_validate(value)
    except ValidationError as e:
        raise HandoffError(f"{who}: output failed {model.__name__} validation: {e.errors()[0]['msg']}") from e


def run_swarm(
    task: Task,
    researcher: Callable[[Task], ResearchBrief],
    coder: Callable[[ResearchBrief, ReviewVerdict | None], CodePatch],
    reviewer: Callable[[CodePatch, ResearchBrief], ReviewVerdict],
) -> Outcome:
    trail = [task.digest()]
    brief = _coerce(ResearchBrief, researcher(task), "researcher")
    if brief.parent_hash != task.digest():
        raise HandoffError("researcher: parent_hash does not match Task (context drift)")
    trail.append(brief.digest())
    known = {c.claim_id for c in brief.claims}

    verdict: ReviewVerdict | None = None
    patch: CodePatch | None = None
    for rnd in range(1, task.max_review_rounds + 1):  # bounded: never while True
        patch = _coerce(CodePatch, coder(brief, verdict), "coder")
        if patch.parent_hash != brief.digest():
            raise HandoffError("coder: parent_hash does not match ResearchBrief (context drift)")
        if patch.revision != rnd:
            raise HandoffError(f"coder: revision {patch.revision} != expected {rnd}")
        for f in patch.files:
            unknown = set(f.justified_by) - known
            if unknown:
                raise HandoffError(
                    f"coder: {f.path} cites claims not in the brief: {sorted(unknown)} (hallucinated grounding)"
                )
        trail.append(patch.digest())
        verdict = _coerce(ReviewVerdict, reviewer(patch, brief), "reviewer")
        if verdict.parent_hash != patch.digest():
            raise HandoffError("reviewer: parent_hash does not match CodePatch (reviewed something else)")
        trail.append(verdict.digest())
        if verdict.approved:
            return Outcome(status="approved", patch=patch, rounds=rnd, trail=tuple(trail))
    return Outcome(status="exhausted", patch=patch, rounds=task.max_review_rounds, trail=tuple(trail))
