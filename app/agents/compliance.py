"""Compliance / PII redaction spoke.

Lightweight regex-based PII masking for the demo. Detects obvious
patterns (credit card, IBAN, email, phone, long digit sequences) and
replaces them with typed tokens, tracking the mapping so we can
optionally re-insert safe originals in the final answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("PHONE", re.compile(r"\+?\d[\d\s().-]{7,}\d")),
]


@dataclass
class RedactionResult:
    redacted: str
    count: int
    mapping: dict[str, str]  # token -> original


def redact(text: str) -> RedactionResult:
    mapping: dict[str, str] = {}
    count = 0

    def _sub(kind: str, match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        token = f"[{kind}_{count}]"
        mapping[token] = match.group(0)
        return token

    redacted = text
    for kind, pattern in _PATTERNS:
        redacted = pattern.sub(lambda m, k=kind: _sub(k, m), redacted)

    return RedactionResult(redacted=redacted, count=count, mapping=mapping)
