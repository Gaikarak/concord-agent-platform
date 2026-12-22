"""Three tiers, one rule: nothing earns context space for free.

 T1 Scratchpad  - last N turns verbatim, hard token budget. Overflow is *demoted*, not dropped.
 T2 Episodic    - compressed summaries of demoted turns (lossy on purpose).
 T3 Semantic    - vector store of durable facts; recalled top-k per query.

Forgetting: every T2/T3 item carries importance, created/last-access time and a TTL.
retention = importance * 0.5^(age/half_life) + 0.1 * log1p(hits). Items under `floor`
or past TTL are evicted by `sweep()`. Frequently recalled items live longer."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict
from collections.abc import Callable

import numpy as np

from .embed import HashEmbedder, tokens

Clock = Callable[[], float]


def extractive_summary(turns: list[str], max_chars: int = 240) -> str:
    """Default compressor: first sentence of each turn, trimmed. Swap for an LLM summariser."""
    parts = []
    for t in turns:
        s = t.strip().split(". ")[0].strip()
        parts.append(s[:80])
    out = " | ".join(parts)
    return out[:max_chars]


@dataclass
class Item:
    id: int
    text: str
    importance: float
    created: float
    last_access: float
    ttl: float
    hits: int = 0
    kind: str = "fact"  # fact | episode


class MemoryEngine:
    def __init__(
        self,
        scratch_budget=300,
        episode_every=4,
        ttl_episode=3600 * 24,
        ttl_fact=3600 * 24 * 30,
        half_life=3600 * 24 * 3,
        floor=0.08,
        clock: Clock | None = None,
        embedder=None,
        summariser=extractive_summary,
    ):
        import time

        self.clock = clock or time.time
        self.emb = embedder or HashEmbedder()
        self.scratch: list[str] = []
        self.scratch_budget, self.episode_every = scratch_budget, episode_every
        self.ttl_episode, self.ttl_fact, self.half_life, self.floor = ttl_episode, ttl_fact, half_life, floor
        self.summariser = summariser
        self.items: dict[int, Item] = {}
        self.vecs: dict[int, np.ndarray] = {}
        self._demoted: list[str] = []
        self._next = 1

    # ---- writes ---------------------------------------------------------
    def observe(self, turn: str) -> None:
        """Add a conversational turn to the scratchpad; demote overflow to episodic."""
        self.scratch.append(turn)
        while sum(tokens(t) for t in self.scratch) > self.scratch_budget and len(self.scratch) > 1:
            self._demoted.append(self.scratch.pop(0))
            if len(self._demoted) >= self.episode_every:
                self._compress()

    def _compress(self) -> None:
        if not self._demoted:
            return
        self._add(self.summariser(self._demoted), importance=0.4, ttl=self.ttl_episode, kind="episode")
        self._demoted = []

    def remember(self, fact: str, importance: float = 0.8) -> int:
        return self._add(fact, importance, self.ttl_fact, "fact")

    def _add(self, text, importance, ttl, kind) -> int:
        now, i = self.clock(), self._next
        self._next += 1
        self.items[i] = Item(i, text, importance, now, now, ttl, 0, kind)
        self.vecs[i] = self.emb.embed(text)
        return i

    # ---- retention / eviction -------------------------------------------
    def retention(self, it: Item) -> float:
        age = self.clock() - it.last_access
        return it.importance * 0.5 ** (age / self.half_life) + 0.1 * math.log1p(it.hits)

    def sweep(self) -> list[int]:
        now, dead = self.clock(), []
        for i, it in list(self.items.items()):
            if now - it.created > it.ttl or self.retention(it) < self.floor:
                dead.append(i)
                del self.items[i], self.vecs[i]
        return dead

    # ---- recall ----------------------------------------------------------
    def recall(self, query: str, k: int = 3, min_sim: float = 0.15) -> list[Item]:
        if not self.items:
            return []
        q = self.emb.embed(query)
        ids = list(self.items)
        sims = np.array([float(self.vecs[i] @ q) for i in ids])
        out = []
        for j in np.argsort(-sims)[:k]:
            if sims[j] >= min_sim:
                it = self.items[ids[j]]
                it.hits += 1
                it.last_access = self.clock()
                out.append(it)
        return out

    def build_context(self, query: str, k: int = 3, max_tokens: int = 600) -> str:
        """What actually goes in the prompt: recalled memory first, then the live scratchpad."""
        mem = [f"[{it.kind}] {it.text}" for it in self.recall(query, k)]
        ctx = "\n".join(mem + self.scratch)
        while tokens(ctx) > max_tokens and mem:
            mem.pop()
            ctx = "\n".join(mem + self.scratch)
        return ctx

    # ---- persistence -----------------------------------------------------
    def save(self, path: str) -> None:
        state = {
            "scratch": self.scratch,
            "demoted": self._demoted,
            "next": self._next,
            "items": [asdict(i) for i in self.items.values()],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f)

    @classmethod
    def load(cls, path: str, **kw) -> MemoryEngine:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        m = cls(**kw)
        m.scratch, m._demoted, m._next = d["scratch"], d["demoted"], d["next"]
        for r in d["items"]:
            it = Item(**r)
            m.items[it.id], m.vecs[it.id] = it, m.emb.embed(it.text)
        return m
