"""The compliance rules the platform can assess. Each rule says where its evidence must come from; the numbers are
extracted from the retrieved regulation text, never hard-coded, so a missing or changed passage yields no claim."""

from __future__ import annotations

import re
from dataclasses import dataclass

RETAIN_AFTER_EXPIRY = re.compile(r"retained for at least (\d+) years? after the expiration date", re.I)
AUDIT_AS_LONG = re.compile(
    r"retained for a period at least as long as that required for the subject electronic records", re.I
)


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    question: str  # what we ask the knowledge base
    sections: tuple  # sec_ids that must appear in the evidence
    param: str  # what the user states
    basis: str


RULES = {
    "batch_record_retention": Rule(
        "batch_record_retention",
        "Batch record retention",
        "How long must batch production and control records be retained after the batch expiration date?",
        ("211.180",),
        "records retained (months after batch expiry)",
        "21 CFR 211.180(a)",
    ),
    "audit_trail_retention": Rule(
        "audit_trail_retention",
        "Audit trail retention",
        "How long must audit trail documentation be retained compared with the electronic records it covers?",
        ("11.10", "211.180"),
        "audit trail retained (months)",
        "21 CFR 11.10(e) with 211.180(a)",
    ),
}


def extract_claims(rule: Rule, passages: dict[str, str]) -> list[dict]:
    """passages: sec_id -> text. Returns claim dicts, or [] when the evidence the rule needs is not all present."""
    retention = RETAIN_AFTER_EXPIRY.search(passages.get("211.180", ""))
    if not retention:
        return []
    claims = [
        {
            "statement": f"Batch records must be retained at least {int(retention.group(1)) * 12} months after batch expiry",
            "source": "21 CFR 211.180(a)",
            "confidence": 0.95,
        }
    ]
    if rule.id == "audit_trail_retention":
        if not AUDIT_AS_LONG.search(passages.get("11.10", "")):
            return []
        claims.append(
            {
                "statement": "Audit trail documentation must be retained at least as long as the electronic records it covers",
                "source": "21 CFR 11.10(e)",
                "confidence": 0.95,
            }
        )
    return claims
