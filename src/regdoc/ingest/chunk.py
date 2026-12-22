"""Structure-aware chunking: never cut a regulation mid-clause if we can avoid it, never lose its address."""

from __future__ import annotations

from ..models import Chunk
from ..textutil import find_refs
from .parse import RawSection

MAX_WORDS = 170


def chunk_sections(
    doc_id: str, doc_title: str, sections: list[RawSection], max_words: int = MAX_WORDS
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for s in sections:
        groups, cur, n = [], [], 0
        for p in s.paragraphs:
            w = len(p.split())
            if cur and n + w > max_words:
                groups.append(cur)
                cur, n = [], 0
            cur.append(p)
            n += w
        if cur:
            groups.append(cur)
        for i, g in enumerate(groups):
            text = "\n".join(g)
            chunks.append(
                Chunk(
                    id=f"{doc_id}:{s.sec_id}#{i}",
                    doc_id=doc_id,
                    doc_title=doc_title,
                    sec_id=s.sec_id,
                    section=f"§ {s.sec_id}",
                    heading=s.heading,
                    path=s.path,
                    text=text,
                    page=s.page,
                    refs=[r for r in find_refs(text) if r != s.sec_id],
                )
            )
    return chunks
