"""RagService: the one object the API, CLI and eval harness all call. Same code path everywhere."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .answer import Answerer
from .index.store import Corpus
from .llm import LLM, llm_from_env
from .models import Answer
from .obs import METRICS, log_event, span
from .retrieve import RetrieveConfig, Retriever


class RagService:
    def __init__(
        self,
        corpus: Corpus,
        llm: LLM | None = None,
        cfg: RetrieveConfig | None = None,
        abstain_below: float | None = None,
    ):
        self.corpus, self.cfg = corpus, cfg or RetrieveConfig()
        self.retriever = Retriever(corpus)
        self.answerer = Answerer(corpus, llm, abstain_below=abstain_below)

    @classmethod
    def from_dir(cls, index_dir: str | Path | None = None) -> RagService:
        d = Path(index_dir or os.environ.get("INDEX_DIR", "data/index"))
        try:
            corpus = Corpus.load(d)
        except (RuntimeError, FileNotFoundError):
            # Index missing or built with an embedder this runtime doesn't have (e.g. model failed to download):
            # rebuild in memory from the committed corpus with whatever embedder is available. Slower start, never down.
            man = json.loads(
                (Path(__file__).resolve().parents[1] / "data/corpus/manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            base = Path(__file__).resolve().parents[1] / "data/corpus"
            corpus = Corpus.from_files([(x["id"], x["title"], base / x["file"]) for x in man["documents"]])
        return cls(corpus, llm_from_env())

    def ask(self, question: str, cfg: RetrieveConfig | None = None) -> Answer:
        question = question.strip()
        if not question or len(question) > 1000:
            raise ValueError("question must be 1-1000 characters")
        timings: dict[str, float] = {}
        with span("ask", timings):
            with span("retrieve", timings):
                passages = self.retriever.retrieve(question, cfg or self.cfg)
            with span("answer", timings):
                ans = self.answerer.answer(question, passages)
        ans.timings_ms = timings
        METRICS.inc("asks")
        METRICS.observe(timings["ask"])
        if ans.abstained:
            METRICS.inc("abstentions")
        log_event(
            evt="ask",
            q=question[:120],
            mode=ans.mode,
            abstained=ans.abstained,
            evidence=ans.evidence_score,
            support=ans.support,
            ms=timings["ask"],
        )
        return ans
