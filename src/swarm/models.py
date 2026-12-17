"""The ONLY things that cross an agent boundary. Frozen, validated, hash-chained.
Free text lives *inside* typed fields, never as the transport."""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


class Task(Strict):
    task_id: str = Field(min_length=1)
    goal: str = Field(min_length=5)
    max_review_rounds: int = Field(default=3, ge=1, le=5)


class Claim(Strict):
    claim_id: str = Field(pattern=r"^C\d+$")
    statement: str = Field(min_length=3)
    source: str = Field(min_length=3)            # URL / doc id: a claim without provenance is rejected
    confidence: float = Field(ge=0.0, le=1.0)


class ResearchBrief(Strict):
    kind: Literal["research_brief"] = "research_brief"
    parent_hash: str                              # digest of the Task this answers
    claims: tuple[Claim, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [c.claim_id for c in self.claims]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate claim_id")
        return self


class FileChange(Strict):
    path: str = Field(pattern=r"^[\w./-]+$")
    content: str
    justified_by: tuple[str, ...] = Field(min_length=1)   # claim_ids this change relies on


class CodePatch(Strict):
    kind: Literal["code_patch"] = "code_patch"
    parent_hash: str                              # digest of the ResearchBrief it was built from
    revision: int = Field(ge=1)
    files: tuple[FileChange, ...] = Field(min_length=1)
    tests_added: int = Field(ge=0)


class Severity(str, Enum):
    blocker = "blocker"
    major = "major"
    nit = "nit"


class Issue(Strict):
    severity: Severity
    path: str
    message: str = Field(min_length=3)


class ReviewVerdict(Strict):
    kind: Literal["review_verdict"] = "review_verdict"
    parent_hash: str                              # digest of the CodePatch reviewed
    approved: bool
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def consistent(self):
        blockers = any(i.severity is Severity.blocker for i in self.issues)
        if self.approved and blockers:
            raise ValueError("cannot approve with blocker issues")
        if not self.approved and not self.issues:
            raise ValueError("rejection must list at least one issue")
        return self


class Outcome(Strict):
    status: Literal["approved", "exhausted"]
    patch: CodePatch
    rounds: int
    trail: tuple[str, ...]      # digests of every artifact, in order: replayable audit
