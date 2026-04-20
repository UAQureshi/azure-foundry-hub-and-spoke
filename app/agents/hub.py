"""Hub orchestrator.

Pipelines the request through the in-process spokes (compliance → profile →
router) and finally delegates to the appropriate Azure AI Foundry prompt
agent via `FoundryAgents`.
"""
from __future__ import annotations

import time
import uuid
from typing import Protocol

import structlog

from ..config import Settings
from ..models import AgentHop, ChatRequest, ChatResponse, Intent
from ..telemetry import tracer
from . import compliance, router
from .foundry_client import AgentInvocation, get_foundry_agents
from .profile import get_profile_store

log = structlog.get_logger(__name__)


class _FoundryRunner(Protocol):
    async def run(self, intent: Intent, prompt: str) -> AgentInvocation: ...


class Hub:
    def __init__(self, settings: Settings, foundry: _FoundryRunner | None = None) -> None:
        self._settings = settings
        self._foundry = foundry or get_foundry_agents(settings)
        self._profiles = get_profile_store()

    async def handle(self, req: ChatRequest) -> ChatResponse:
        t = tracer()
        session_id = req.session_id or f"sess-{uuid.uuid4().hex[:12]}"
        hops: list[AgentHop] = []

        with t.start_as_current_span("hub.handle") as span:
            span.set_attribute("customer.id", req.customer_id)
            span.set_attribute("session.id", session_id)

            # 1) Compliance / PII redaction
            t0 = time.perf_counter()
            with t.start_as_current_span("agent.compliance"):
                redaction = compliance.redact(req.message)
            hops.append(
                AgentHop(
                    agent="compliance",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    summary=f"redactions={redaction.count}",
                )
            )

            # 2) Profile / memory
            t0 = time.perf_counter()
            with t.start_as_current_span("agent.profile"):
                self._profiles.append_message(req.customer_id, redaction.redacted)
                context_block = self._profiles.context_block(req.customer_id)
            hops.append(
                AgentHop(
                    agent="profile",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    summary="profile loaded",
                )
            )

            # 3) Intent routing
            t0 = time.perf_counter()
            with t.start_as_current_span("agent.router") as rspan:
                intent = router.classify(redaction.redacted)
                rspan.set_attribute("intent", intent.value)
            hops.append(
                AgentHop(
                    agent="router",
                    intent=intent,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    summary=f"intent={intent.value}",
                )
            )

            # 4) Foundry spoke
            prompt = (
                f"{context_block}\n\n"
                f"Customer question (PII redacted):\n{redaction.redacted}"
            )
            t0 = time.perf_counter()
            with t.start_as_current_span("agent.foundry") as fspan:
                fspan.set_attribute("gen_ai.system", "azure-ai-foundry")
                fspan.set_attribute("gen_ai.request.model", self._settings.foundry_model_deployment)
                try:
                    invocation = await self._foundry.run(intent, prompt)
                    answer = invocation.answer
                    routed_to = invocation.agent_name
                except Exception as exc:  # noqa: BLE001 - surface graceful fallback
                    log.exception("foundry.invocation_failed", intent=intent.value)
                    span.record_exception(exc)
                    answer = (
                        "I can't reach the specialist agent right now. Please try again "
                        "in a moment; a human advisor can also help."
                    )
                    routed_to = "fallback"
            hops.append(
                AgentHop(
                    agent="foundry",
                    intent=intent,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    summary=routed_to,
                )
            )

            log.info(
                "hub.completed",
                intent=intent.value,
                routed_to=routed_to,
                redactions=redaction.count,
                session_id=session_id,
            )

            return ChatResponse(
                answer=answer,
                intent=intent,
                routed_to=routed_to,
                session_id=session_id,
                redactions=redaction.count,
                hops=hops,
            )
