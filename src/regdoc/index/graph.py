"""Cross-reference graph. Regulations constantly say 'as required by § 211.68': that edge is signal a pure
text retriever throws away. Nodes = sections, edges = citations (directed). Expansion follows them both ways."""

from __future__ import annotations

from collections import defaultdict

from ..models import Chunk


class RefGraph:
    def __init__(self):
        self.out: dict[str, set[str]] = defaultdict(set)  # sec -> sections it cites
        self.inn: dict[str, set[str]] = defaultdict(set)  # sec -> sections citing it
        self.chunks_of: dict[str, list[int]] = defaultdict(list)  # sec -> chunk indices

    def build(self, chunks: list[Chunk]) -> RefGraph:
        self.out.clear()
        self.inn.clear()
        self.chunks_of.clear()
        for i, c in enumerate(chunks):
            self.chunks_of[c.sec_id].append(i)
        known = set(self.chunks_of)
        for c in chunks:
            for r in c.refs:
                if r in known and r != c.sec_id:  # dangling refs (to docs we don't hold) are ignored
                    self.out[c.sec_id].add(r)
                    self.inn[r].add(c.sec_id)
        return self

    def neighbours(self, sec: str) -> tuple[set[str], set[str]]:
        return self.out.get(sec, set()), self.inn.get(sec, set())

    def expand(
        self,
        seeds: list[tuple[str, float]],
        decay_out: float = 0.6,
        decay_in: float = 0.35,
        max_new: int = 12,
    ) -> list[tuple[int, float]]:
        """seeds: [(sec_id, score)]. Returns chunk indices of neighbouring sections with decayed scores."""
        acc: dict[str, float] = defaultdict(float)
        seed_secs = {s for s, _ in seeds}
        for sec, sc in seeds:
            o, i = self.neighbours(sec)
            for n in o:
                if n not in seed_secs:
                    acc[n] += sc * decay_out
            for n in i:
                if n not in seed_secs:
                    acc[n] += sc * decay_in
        ranked = sorted(acc.items(), key=lambda x: -x[1])[:max_new]
        return [(ci, s) for sec, s in ranked for ci in self.chunks_of[sec]]

    def stats(self) -> dict:
        return {"sections": len(self.chunks_of), "edges": sum(len(v) for v in self.out.values())}
