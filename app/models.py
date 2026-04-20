"""Pydantic v2 request/response schemas."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Intent(str, Enum):
    ACCOUNTS = "accounts"
    LOANS = "loans"
    FRAUD = "fraud"
    SMALLTALK = "smalltalk"


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str = Field(min_length=1, max_length=64, examples=["cust-001"])
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, max_length=64)


class AgentHop(BaseModel):
    agent: str
    intent: Intent | None = None
    duration_ms: int
    summary: str | None = None


class ChatResponse(BaseModel):
    answer: str
    intent: Intent
    routed_to: str
    session_id: str
    redactions: int = 0
    hops: list[AgentHop] = Field(default_factory=list)
    usage: dict[str, Any] | None = None


class Health(BaseModel):
    status: str = "ok"
    foundry_enabled: bool
    telemetry_enabled: bool
