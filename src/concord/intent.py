"""Turn a plain-language request into a rule + parameters. Deliberately small, rule-based and inspectable."""
from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(year|yr|month|mo)s?\b", re.I)


@dataclass
class Intent:
    kind: str                       # rule id | "qa"
    months: int | None = None       # stated practice, if any
    fact: str | None = None         # a statement worth remembering


def parse_months(text: str) -> int | None:
    m = _NUM.search(text)
    if not m:
        return None
    n = float(m.group(1))
    return int(round(n * 12)) if m.group(2).lower().startswith(("y",)) else int(round(n))


FIRST_PERSON = re.compile(r"\b(we|our|us|my|i)\b|\b(complian\w*|comply|compliant)\b", re.I)
QUESTION_OPENER = re.compile(r"^\s*(how long|what|which|who|when|why|where|does|do the|is there)\b", re.I)


def parse(text: str) -> Intent:
    """An ASSESSMENT is about the user's own practice (first person, a stated period, or the word 'compliant').
    A general question about what the rules say stays a Q&A and is answered from the regulations."""
    t = text.lower()
    months = parse_months(text)
    about_us = bool(FIRST_PERSON.search(text)) or months is not None
    if QUESTION_OPENER.match(text) and not FIRST_PERSON.search(text):
        about_us = False
    if not about_us:
        return Intent("qa")
    if "audit trail" in t:
        kind = "audit_trail_retention"
    elif re.search(r"batch|production record|production and control record", t):
        kind = "batch_record_retention"
    else:
        return Intent("qa")
    return Intent(kind, months, text.strip() if months is not None else None)
