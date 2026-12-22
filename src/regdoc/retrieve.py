"""Hybrid retrieval: BM25 + dense + cross-reference graph, fused with Reciprocal Rank Fusion, then reranked.

Every stage is switchable so the eval harness can ablate it: bm25 | vector | hybrid | hybrid+graph | hybrid+graph+rerank."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .index.store import Corpus
from .models import Passage
from .textutil import content_terms, find_refs

MODES = ("bm25", "vector", "hybrid", "hybrid+graph", "hybrid+graph+rerank")


@dataclass
class RetrieveConfig:
    mode: str = "hybrid+graph+rerank"
    k: int = 6
    pool: int = 30
    rrf_k: int = 60
    graph_seeds: int = 4
    w_bm25: float = 1.0
    w_vec: float = 0.8
    graph_slots: int = 2  # result slots reserved for cross-reference neighbours
    w_exact: float = 1.5


def rrf(lists: dict[str, list[int]], weights: dict[str, float], k: int) -> dict[int, dict[str, float]]:
    """Reciprocal Rank Fusion: score(d) = sum_i w_i / (k + rank_i(d)). Scale-free, so BM25 and cosine mix safely."""
    out: dict[int, dict[str, float]] = defaultdict(dict)
    for name, ids in lists.items():
        for rank, d in enumerate(ids, 1):
            out[d][name] = weights[name] / (k + rank)
    return out


class Retriever:
    def __init__(self, corpus: Corpus):
        self.c = corpus

    def retrieve(self, query: str, cfg: RetrieveConfig | None = None) -> list[Passage]:
        cfg = cfg or RetrieveConfig()
        if cfg.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        c = self.c
        lists: dict[str, list[int]] = {}
        w = {"bm25": cfg.w_bm25, "vector": cfg.w_vec, "exact": cfg.w_exact}

        if cfg.mode != "vector":
            lists["bm25"] = [i for i, _ in c.bm25.search(query, cfg.pool)]
        if cfg.mode != "bm25":
            lists["vector"] = [i for i, _ in c.vec.search(query, cfg.pool)]
            exact = [
                i for r in find_refs(query) for i in c.by_sec.get(r, [])
            ]  # user named a section explicitly
            if exact:
                lists["exact"] = exact

        fused = rrf(lists, w, cfg.rrf_k)
        scored = sorted(((sum(p.values()), d, p) for d, p in fused.items()), key=lambda x: -x[0])
        if cfg.mode.endswith("rerank"):
            scored = self._rerank(query, scored[: cfg.pool])

        # Graph evidence gets RESERVED SLOTS rather than an additive score. RRF scores are nearly flat across the
        # top ranks, so any additive bonus lets a loosely related neighbour leapfrog a strong text hit (measured:
        # MRR 0.93 -> 0.58). Text relevance keeps its order; neighbours of the best sections fill the last slots.
        top = scored[: cfg.k]
        slots = min(cfg.graph_slots, cfg.k // 3)  # never let neighbours evict the text hits when k is small
        if slots and cfg.mode.startswith("hybrid+graph") and scored:
            seeds, seen = [], set()
            for sc, d, _ in scored:
                sec = c.chunks[d].sec_id
                if sec not in seen:
                    seen.add(sec)
                    seeds.append((sec, sc))
                if len(seeds) >= cfg.graph_seeds:
                    break
            have = {d for _, d, _ in scored[: cfg.k - slots]}
            extra, taken = [], set()
            for ci, gs in c.graph.expand(seeds):
                if ci not in have and ci not in taken and len(extra) < slots:
                    taken.add(ci)
                    extra.append((ci, gs))
            if extra:
                floor = scored[min(cfg.k, len(scored)) - 1][0] * 0.999
                keep = scored[: cfg.k - len(extra)]
                top = keep + [(floor, ci, {"graph": round(gs, 5)}) for ci, gs in extra]
        return [
            Passage(chunk=c.chunks[d], score=round(s, 5), sources={k: round(v, 5) for k, v in p.items()})
            for s, d, p in top
        ]

    def _rerank(self, query: str, scored):
        """Cheap cross-feature reranker: idf-weighted query coverage + heading hit + fused prior."""
        q = set(content_terms(query))
        if not q:
            return scored
        idf = {t: self.c.bm25.idf(t) for t in q}
        z = sum(idf.values()) or 1.0
        top_fused = scored[0][0] if scored else 1.0
        out = []
        for s, d, p in scored:
            ch = self.c.chunks[d]
            body = set(content_terms(ch.index_text))
            cov = sum(idf[t] for t in q if t in body) / z
            head = set(content_terms(ch.heading))
            hbonus = len(q & head) / max(len(head), 1) * 0.15
            final = 0.45 * (s / top_fused) + 0.55 * cov + hbonus
            out.append((final, d, {**p, "rerank": round(final, 4)}))
        return sorted(out, key=lambda x: -x[0])
