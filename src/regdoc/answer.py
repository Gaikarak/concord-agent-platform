"""Grounded answering. Three guarantees, in order: (1) abstain when the evidence isn't there, (2) every sentence
carries a citation, (3) an independent verifier checks each sentence against the passages it cites."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .index.store import Corpus
from .llm import LLM
from .models import Answer, Citation, Passage
from .textutil import content_terms, find_refs, sentences

SYSTEM = (
    "You answer questions about regulations using ONLY the numbered passages. Reply with JSON: "
    '{"sentences":[{"text":"...","cites":[1,2]}]}. Every sentence must cite at least one passage number. '
    'If the passages do not contain the answer, reply {"sentences":[]}. Never use outside knowledge.'
)
ABSTAIN_TEXT = "I can't find this in the indexed regulations."


CALIB_PATH = Path(__file__).resolve().parents[1] / "data" / "calibration.json"
DEFAULT_CALIB = {"lo": 0.0, "hi": 1.0, "w": 0.5, "threshold": 0.3}


def load_calibration(embedder_name: str) -> dict:
    try:
        return {**DEFAULT_CALIB, **json.loads(CALIB_PATH.read_text(encoding="utf-8")).get(embedder_name, {})}
    except FileNotFoundError:
        return dict(DEFAULT_CALIB)


class Answerer:
    def __init__(
        self,
        corpus: Corpus,
        llm: LLM | None = None,
        abstain_below: float | None = None,
        support_floor: float = 0.6,
        verify_tau: float = 0.5,
        n_sentences: int = 3,
        calibration: dict | None = None,
    ):
        self.c, self.llm = corpus, llm
        self.cal = calibration or load_calibration(corpus.embedder.name)
        self.abstain_below = self.cal["threshold"] if abstain_below is None else abstain_below
        self.support_floor, self.tau, self.n_sent = support_floor, verify_tau, n_sentences
        self.maxidf = math.log(1 + (corpus.bm25.n + 0.5) / 0.5)

    # ---- evidence & verification primitives ------------------------------
    def evidence_parts(self, question: str, passages: list[Passage]) -> tuple[float, float]:
        """(lexical coverage, best dense cosine). Words the corpus has NEVER seen carry the maximum idf weight:
        asking about 'GDPR' or 'ibuprofen' is strong evidence the answer is not here."""
        q = set(content_terms(question))
        if not q or not passages:
            return 0.0, 0.0
        idf = {t: (self.c.bm25.idf(t) or self.maxidf) for t in q}
        z = sum(idf.values())
        lex = max(sum(idf[t] for t in q if t in set(content_terms(p.chunk.index_text))) / z for p in passages)
        qv = self.c.vec.query_vec(question)
        cos = max(float(self.c.vec.mat[self.c.idx_of[p.chunk.id]] @ qv) for p in passages)
        return lex, cos

    def combine(self, lex: float, cos: float) -> float:
        lo, hi, w = self.cal["lo"], self.cal["hi"], self.cal["w"]
        dense = min(1.0, max(0.0, (cos - lo) / (hi - lo)))
        return w * lex + (1 - w) * dense

    def evidence_score(self, question: str, passages: list[Passage]) -> float:
        return self.combine(*self.evidence_parts(question, passages))

    def support_of(self, sentence: str, cited: list[Passage]) -> float:
        terms = set(content_terms(re.sub(r"\[\d+\]", "", sentence)))
        if not terms or not cited:
            return 0.0
        body = set(content_terms(" ".join(p.chunk.text + " " + p.chunk.heading for p in cited)))
        return len(terms & body) / len(terms)

    # ---- public ----------------------------------------------------------
    def answer(self, question: str, passages: list[Passage]) -> Answer:
        ev = self.evidence_score(question, passages)
        base = dict(question=question, retrieved=passages, evidence_score=round(ev, 3))
        if ev < self.abstain_below:
            near = ", ".join(dict.fromkeys(f"{p.chunk.section} ({p.chunk.doc_title})" for p in passages[:3]))
            return Answer(
                answer=ABSTAIN_TEXT + (f" Closest sections: {near}." if near else ""),
                abstained=True,
                abstain_reason=f"evidence {ev:.2f} < {self.abstain_below}",
                mode="abstain",
                **base,
            )
        if self.llm:
            a = self._llm_answer(question, passages, base)
            if a is not None:
                return a
            ans = self._extractive(question, passages, base)
            ans.mode = "llm->extractive"
            return ans
        return self._extractive(question, passages, base)

    # ---- extractive (default, no model) ----------------------------------
    def _extractive(self, question: str, passages: list[Passage], base: dict) -> Answer:
        q = set(content_terms(question))
        idf = {t: self.c.bm25.idf(t) or 0.5 for t in q}
        z = sum(idf.values()) or 1.0
        cands = []  # (score, passage_rank, pos, sentence)
        for pr, p in enumerate(passages[:4]):
            for pos, s in enumerate(sentences(p.chunk.text)):
                st = set(content_terms(s))
                cov = sum(idf[t] for t in q if t in st) / z
                if cov > 0:
                    cands.append((cov - 0.02 * pr, pr, pos, s))
        cands.sort(key=lambda x: -x[0])
        picked, per = [], {}
        floor = cands[0][0] * 0.7 if cands else 0.0  # drop sentences far weaker than the best match
        for sc, pr, pos, s in cands:
            if sc < floor or per.get(pr, 0) >= 2:
                continue
            picked.append((pr, pos, s))
            per[pr] = per.get(pr, 0) + 1
            if len(picked) >= self.n_sent:
                break
        picked.sort()
        items = [(pr, passages[pr].chunk, s) for pr, _, s in picked]  # (order key, chunk, sentence)

        # Reference-following: "...as required by § 1.6" means the answer lives in § 1.6. Quote it too.
        have = {c.id for _, c, _ in items}
        followed = 0
        for _, _, s in list(items):
            for ref in find_refs(s):
                for ci in self.c.by_sec.get(ref, [])[:1]:
                    tgt = self.c.chunks[ci]
                    if tgt.id not in have and followed < 2:
                        sent = sentences(tgt.text)
                        if sent:
                            items.append((100 + followed, tgt, sent[0]))
                            have.add(tgt.id)
                            followed += 1

        cites, order, parts, sups = [], {}, [], []
        for _, ch, s in items:
            if ch.id not in order:
                order[ch.id] = len(order) + 1
                cites.append(
                    Citation(
                        n=order[ch.id],
                        chunk_id=ch.id,
                        doc_title=ch.doc_title,
                        section=ch.section,
                        heading=ch.heading,
                        quote=s,
                    )
                )
            parts.append(f"{s} [{order[ch.id]}]")
            sups.append(self.support_of(s, [Passage(chunk=ch, score=0)]))
        return Answer(
            answer=" ".join(parts),
            citations=cites,
            support=round(sum(sups) / max(len(sups), 1), 3),
            mode="extractive",
            **base,
        )

    # ---- LLM + verifier --------------------------------------------------
    def _llm_answer(self, question: str, passages: list[Passage], base: dict) -> Answer | None:
        ctx = "\n\n".join(
            f"[{i}] {p.chunk.doc_title} {p.chunk.section} {p.chunk.heading}\n{p.chunk.text}"
            for i, p in enumerate(passages, 1)
        )
        try:
            raw = self.llm.complete(SYSTEM, f"Passages:\n{ctx}\n\nQuestion: {question}")
            data = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
            sents = data["sentences"]
        except Exception:
            return None  # transport / JSON failure: caller falls back to extractive
        if not sents:
            return None
        out, cites, used = [], [], {}
        sups = []
        for s in sents:
            ids = [i for i in s.get("cites", []) if isinstance(i, int) and 1 <= i <= len(passages)]
            if not ids:
                return None  # a sentence without a citation violates the contract
            sup = self.support_of(s["text"], [passages[i - 1] for i in ids])
            sups.append(sup)
            for i in ids:
                if i not in used:
                    used[i] = len(used) + 1
                    p = passages[i - 1].chunk
                    cites.append(
                        Citation(
                            n=used[i],
                            chunk_id=p.id,
                            doc_title=p.doc_title,
                            section=p.section,
                            heading=p.heading,
                            quote=p.text[:260],
                            supported=sup >= self.tau,
                        )
                    )
            out.append(f"{s['text'].strip()} " + "".join(f"[{used[i]}]" for i in ids))
        support = sum(sups) / len(sups)
        if support < self.support_floor:
            return None  # verifier rejects: don't ship an unsupported answer
        return Answer(answer=" ".join(out), citations=cites, support=round(support, 3), mode="llm", **base)
