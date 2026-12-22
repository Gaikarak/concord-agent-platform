import re

STOP = frozenset(
    """a an and are as at be been being but by can could do does for from had has have how i if in into is it its may
might must no not of on or our shall should so such than that the their them then there these they this those to under upon was were what when where
which who whom why will with within without would you your any each per""".split()
)
_tok = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
_sec = re.compile(r"(?:§+|\bsections?\b|\bparts?\b)\s*(\d{1,3}\.\d{1,4})", re.I)


def stem(w: str) -> str:
    """Deliberately tiny stemmer: deterministic, dependency-free, good enough for regulatory English."""
    if len(w) > 5 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ations", "ation", "ings", "ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return [stem(t) for t in _tok.findall(text.lower())]


def content_terms(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOP and len(t) > 1]


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.;:])\s+(?=[A-Z(§\d])", re.sub(r"\s+", " ", text).strip())
    return [p.strip() for p in parts if len(p.strip()) > 20]


def find_refs(text: str) -> list[str]:
    seen, out = set(), []
    for m in _sec.finditer(text):
        s = m.group(1)
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out
