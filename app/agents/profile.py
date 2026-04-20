"""Customer profile / short-term memory spoke (in-memory).

Good enough for a demo — production would back this with Cosmos DB or Redis.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from threading import Lock


@dataclass
class CustomerContext:
    customer_id: str
    tier: str = "standard"  # e.g., standard | premium | private
    recent_messages: deque[str] = field(default_factory=lambda: deque(maxlen=10))


class ProfileStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._profiles: dict[str, CustomerContext] = {}
        self._seeds = {
            "cust-001": "premium",
            "cust-002": "standard",
            "cust-003": "private",
        }
        self._sessions: dict[str, str] = defaultdict(lambda: "default")

    def get(self, customer_id: str) -> CustomerContext:
        with self._lock:
            ctx = self._profiles.get(customer_id)
            if ctx is None:
                ctx = CustomerContext(
                    customer_id=customer_id,
                    tier=self._seeds.get(customer_id, "standard"),
                )
                self._profiles[customer_id] = ctx
            return ctx

    def append_message(self, customer_id: str, message: str) -> None:
        ctx = self.get(customer_id)
        with self._lock:
            ctx.recent_messages.append(message)

    def context_block(self, customer_id: str) -> str:
        ctx = self.get(customer_id)
        history = "\n".join(f"- {m}" for m in ctx.recent_messages)
        return (
            f"Customer profile\n"
            f"  id: {ctx.customer_id}\n"
            f"  tier: {ctx.tier}\n"
            f"Recent messages:\n{history or '  (none)'}"
        )


_store: ProfileStore | None = None


def get_profile_store() -> ProfileStore:
    global _store
    if _store is None:
        _store = ProfileStore()
    return _store
