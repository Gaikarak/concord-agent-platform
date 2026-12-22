"""Parsers -> list[RawSection]. Supported: eCFR XML (primary), Markdown, plain text, PDF (pypdf)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RawSection:
    sec_id: str
    heading: str
    paragraphs: list[str]
    path: list[str] = field(default_factory=list)
    page: int | None = None


def _flat(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def parse_ecfr_xml(xml_text: str) -> list[RawSection]:
    """eCFR 'full' XML: DIV5=PART, DIV6=SUBPART, DIV8 TYPE=SECTION (N='§ 11.10') with HEAD + P children."""
    root = ET.fromstring(xml_text)
    out: list[RawSection] = []

    def walk(el, path):
        tag = el.tag
        if tag.startswith("DIV") and el.get("TYPE") == "SECTION":
            head = next((c for c in el if c.tag == "HEAD"), None)
            htxt = _flat(head) if head is not None else ""
            m = re.search(r"§+\s*(\d{1,3}\.\d{1,4})\s*(.*)", htxt) or re.search(
                r"(\d{1,3}\.\d{1,4})\s*(.*)", el.get("N", "")
            )
            if not m:
                return
            paras = [_flat(c) for c in el if c.tag in ("P", "FP", "EXTRACT") and _flat(c)]
            if paras:
                out.append(RawSection(m.group(1), m.group(2).strip(" ."), paras, list(path)))
            return
        new = list(path)
        if tag.startswith("DIV") and el.get("TYPE") in ("PART", "SUBPART", "SUBCHAP", "CHAPTER", "SUBJGRP"):
            head = next((c for c in el if c.tag == "HEAD"), None)
            if head is not None:
                new.append(_flat(head)[:90])
        for c in el:
            walk(c, new)

    walk(root, [])
    return out


_MD_H = re.compile(r"^(#{1,4})\s+(?:§\s*)?(\d{1,3}\.\d{1,4})\s*[-–—:.]?\s*(.*)$")


def parse_markdown(text: str) -> list[RawSection]:
    out, cur, trail = [], None, []
    for line in text.splitlines():
        m = _MD_H.match(line)
        if m:
            if cur and cur.paragraphs:
                out.append(cur)
            cur = RawSection(m.group(2), m.group(3).strip(), [], list(trail))
        elif line.startswith("#"):
            trail = [line.lstrip("# ").strip()[:90]]
        elif cur is not None and line.strip():
            cur.paragraphs.append(line.strip())
    if cur and cur.paragraphs:
        out.append(cur)
    return out


def parse_pdf(path: Path) -> list[RawSection]:
    from pypdf import PdfReader

    sections: list[RawSection] = []
    cur = None
    head = re.compile(r"^\s*§?\s*(\d{1,3}\.\d{1,4})\s+([A-Z][^\n]{3,100})$")
    for pno, page in enumerate(PdfReader(str(path)).pages, 1):
        for line in (page.extract_text() or "").splitlines():
            m = head.match(line)
            if m:
                if cur and cur.paragraphs:
                    sections.append(cur)
                cur = RawSection(m.group(1), m.group(2).strip(" ."), [], [], pno)
            elif cur is not None and line.strip():
                cur.paragraphs.append(line.strip())
    if cur and cur.paragraphs:
        sections.append(cur)
    return sections


def parse_file(path: Path) -> list[RawSection]:
    suf = path.suffix.lower()
    if suf == ".xml":
        return parse_ecfr_xml(path.read_text(encoding="utf-8"))
    if suf in (".md", ".txt"):
        return parse_markdown(path.read_text(encoding="utf-8"))
    if suf == ".pdf":
        return parse_pdf(path)
    raise ValueError(f"unsupported file type: {suf}")
