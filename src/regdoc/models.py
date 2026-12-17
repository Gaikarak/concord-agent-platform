"""Typed contracts shared by every layer. Nothing crosses a boundary as a loose dict."""
from __future__ import annotations

from pydantic import BaseModel, Field


class Chunk(BaseModel):
    id: str                       # "<doc_id>:<sec_id>#<n>"  (stable across re-ingestion)
    doc_id: str
    doc_title: str
    sec_id: str                   # normalised section number, e.g. "11.10"
    section: str                  # display label, e.g. "§ 11.10"
    heading: str                  # section title
    path: list[str] = Field(default_factory=list)   # e.g. ["Part 11", "Subpart B", ...]
    text: str                     # raw passage text (what we quote)
    page: int | None = None
    refs: list[str] = Field(default_factory=list)   # sec_ids this chunk cites

    @property
    def index_text(self) -> str:
        """Contextual chunk header: retrieval sees where a passage lives, not just what it says."""
        return f"{self.doc_title} {self.section} {self.heading}. {self.text}"


class Passage(BaseModel):
    chunk: Chunk
    score: float
    sources: dict[str, float] = Field(default_factory=dict)   # which retrievers contributed (bm25/vector/graph/rerank)


class Citation(BaseModel):
    n: int
    chunk_id: str
    doc_title: str
    section: str
    heading: str
    quote: str
    supported: bool = True


class Answer(BaseModel):
    question: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    abstained: bool = False
    abstain_reason: str | None = None
    evidence_score: float = 0.0       # how well the best passage covers the question
    support: float = 0.0              # share of answer content backed by its citations (0..1)
    mode: str = "extractive"          # extractive | llm | llm->extractive
    retrieved: list[Passage] = Field(default_factory=list)
    timings_ms: dict[str, float] = Field(default_factory=dict)
