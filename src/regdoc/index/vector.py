"""Dense retrieval. Embedders are pluggable; the default is dependency-free so the system runs and tests offline.
EMBEDDER=fast selects fastembed (ONNX bge-small, no torch) when installed; any failure falls back to hashing."""

from __future__ import annotations

import hashlib
import os
from typing import Protocol

import numpy as np

from ..textutil import content_terms


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashEmbedder:
    """Signed feature hashing over stems + bigrams, L2-normalised. Lexical, deterministic, zero downloads."""

    name, dim = "hash-512", 512

    def embed(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for r, t in enumerate(texts):
            terms = content_terms(t)
            feats = terms + [f"{a}_{b}" for a, b in zip(terms, terms[1:])]
            for f in feats:
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
                out[r, h % self.dim] += (1.0 if "_" not in f else 0.6) * (1 if (h >> 63) & 1 else -1)
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(n == 0, 1, n)


class FastEmbedder:
    name = "bge-small-en-v1.5"
    dim = 384

    def __init__(self):
        from fastembed import TextEmbedding

        self.m = TextEmbedding("BAAI/bge-small-en-v1.5")

    def embed(self, texts):
        v = np.array(list(self.m.embed(texts)), dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


def make_embedder(kind: str | None = None) -> Embedder:
    kind = kind or os.environ.get("EMBEDDER", "hash")
    if kind == "fast":
        try:
            return FastEmbedder()
        except Exception:
            pass
    return HashEmbedder()


class VectorIndex:
    def __init__(self, embedder: Embedder):
        self.emb, self.mat = embedder, np.zeros((0, embedder.dim), dtype=np.float32)
        self._qc: dict[str, np.ndarray] = {}

    def query_vec(self, q: str) -> np.ndarray:
        """Embed once per question: retrieval and the evidence check share the same vector."""
        v = self._qc.get(q)
        if v is None:
            if len(self._qc) > 256:
                self._qc.clear()
            v = self._qc[q] = self.emb.embed([q])[0]
        return v

    def build(self, texts: list[str], batch: int = 64) -> VectorIndex:
        parts = [self.emb.embed(texts[i : i + batch]) for i in range(0, len(texts), batch)]
        self.mat = np.vstack(parts) if parts else self.mat
        return self

    def search(self, query: str, k: int = 20) -> list[tuple[int, float]]:
        if not len(self.mat):
            return []
        s = self.mat @ self.query_vec(query)
        top = np.argpartition(-s, min(k, len(s) - 1))[:k]
        return [(int(i), float(s[i])) for i in sorted(top, key=lambda i: -s[i])]
