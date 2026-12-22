"""Okapi BM25 over an inverted index. Own implementation: no dependency, inspectable, fast enough for ~10^5 chunks."""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from ..textutil import content_terms


class BM25:
    def __init__(self, k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)  # term -> [(doc, tf)]
        self.len: list[int] = []
        self.avg = 0.0
        self.n = 0

    def build(self, texts: list[str]) -> BM25:
        self.post.clear()
        self.len = []
        for i, t in enumerate(texts):
            terms = content_terms(t)
            self.len.append(len(terms))
            for term, tf in Counter(terms).items():
                self.post[term].append((i, tf))
        self.n = len(texts)
        self.avg = sum(self.len) / max(self.n, 1)
        return self

    def idf(self, term: str) -> float:
        df = len(self.post.get(term, ()))
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5)) if df else 0.0

    def search(self, query: str, k: int = 20) -> list[tuple[int, float]]:
        scores: dict[int, float] = defaultdict(float)
        for term in set(content_terms(query)):
            idf = self.idf(term)
            for doc, tf in self.post.get(term, ()):
                denom = tf + self.k1 * (1 - self.b + self.b * self.len[doc] / (self.avg or 1))
                scores[doc] += idf * tf * (self.k1 + 1) / denom
        return sorted(scores.items(), key=lambda x: -x[1])[:k]
