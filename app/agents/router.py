"""Intent classification spoke.

Uses a small keyword/regex heuristic for the demo. In production this would
be a small LLM call or a fine-tuned classifier; swap `classify` out without
touching the hub.
"""
from __future__ import annotations

import re

from ..models import Intent

_KEYWORDS: dict[Intent, tuple[str, ...]] = {
    Intent.FRAUD: (
        "fraud", "stolen", "unauthori", "dispute", "chargeback",
        "scam", "suspicious", "didn't make", "didn t make",
    ),
    Intent.LOANS: (
        "loan", "mortgage", "credit", "borrow", "interest rate",
        "refinanc", "emi", "installment", "instalment",
    ),
    Intent.ACCOUNTS: (
        "balance", "account", "transaction", "statement", "transfer",
        "deposit", "withdraw", "iban", "routing",
    ),
}


def classify(message: str) -> Intent:
    lowered = message.lower()
    scores: dict[Intent, int] = {intent: 0 for intent in Intent}
    for intent, words in _KEYWORDS.items():
        for w in words:
            if re.search(rf"\b{re.escape(w)}", lowered):
                scores[intent] += 1
    top = max(scores, key=lambda k: scores[k])
    return top if scores[top] > 0 else Intent.SMALLTALK
