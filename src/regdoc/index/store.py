"""Corpus index: build once, persist, load fast. Layout: chunks.jsonl + vectors.npy + meta.json (BM25 and graph rebuild in ms)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..ingest.chunk import chunk_sections
from ..ingest.parse import parse_file
from ..models import Chunk
from .bm25 import BM25
from .graph import RefGraph
from .vector import Embedder, VectorIndex, make_embedder


class Corpus:
    def __init__(self, chunks: list[Chunk], embedder: Embedder, vec: VectorIndex | None = None):
        self.chunks, self.embedder = chunks, embedder
        texts = [c.index_text for c in chunks]
        self.bm25 = BM25().build(texts)
        self.vec = vec or VectorIndex(embedder).build(texts)
        self.graph = RefGraph().build(chunks)
        self.idx_of = {c.id: i for i, c in enumerate(chunks)}
        self.by_sec: dict[str, list[int]] = self.graph.chunks_of

    @classmethod
    def from_files(cls, files: list[tuple[str, str, Path]], embedder: Embedder | None = None) -> Corpus:
        """files: [(doc_id, doc_title, path)]"""
        chunks: list[Chunk] = []
        for doc_id, title, p in files:
            chunks += chunk_sections(doc_id, title, parse_file(Path(p)))
        return cls(chunks, embedder or make_embedder())

    def save(self, d: Path) -> None:
        d.mkdir(parents=True, exist_ok=True)
        (d / "chunks.jsonl").write_text("\n".join(c.model_dump_json() for c in self.chunks), encoding="utf-8")
        np.save(d / "vectors.npy", self.vec.mat)
        (d / "meta.json").write_text(
            json.dumps({"embedder": self.embedder.name, "n": len(self.chunks)}), encoding="utf-8"
        )

    @classmethod
    def load(cls, d: Path, embedder: Embedder | None = None) -> Corpus:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        emb = embedder or make_embedder()
        if emb.name != meta["embedder"]:
            raise RuntimeError(
                f"index built with {meta['embedder']}, runtime embedder is {emb.name}: rebuild the index"
            )
        chunks = [
            Chunk.model_validate_json(l)
            for l in (d / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
            if l
        ]
        vec = VectorIndex(emb)
        vec.mat = np.load(d / "vectors.npy")
        return cls(chunks, emb, vec)

    def stats(self) -> dict:
        return {
            "chunks": len(self.chunks),
            "docs": len({c.doc_id for c in self.chunks}),
            "embedder": self.embedder.name,
            **{f"graph_{k}": v for k, v in self.graph.stats().items()},
        }
