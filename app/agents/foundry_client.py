"""Thin wrapper around Microsoft Agent Framework's FoundryAgent.

Holds one FoundryAgent instance per Azure AI Foundry prompt-agent we
registered with `infra/create-foundry-agents.sh`. The hub routes to these
based on the detected intent.
"""
from __future__ import annotations

from dataclasses import dataclass

from agent_framework.foundry import FoundryAgent  # type: ignore[import-not-found]
from azure.identity.aio import DefaultAzureCredential

from ..config import Settings
from ..models import Intent


@dataclass
class AgentInvocation:
    agent_name: str
    answer: str


class FoundryAgents:
    """Lazy pool of FoundryAgent clients keyed by Intent."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._credential: DefaultAzureCredential | None = None
        self._agents: dict[Intent, FoundryAgent] = {}

    def _agent_name_for(self, intent: Intent) -> str:
        match intent:
            case Intent.ACCOUNTS:
                return self._settings.foundry_agent_accounts
            case Intent.LOANS:
                return self._settings.foundry_agent_loans
            case Intent.FRAUD:
                return self._settings.foundry_agent_fraud
            case _:
                return self._settings.foundry_agent_accounts

    def _get_or_create(self, intent: Intent) -> FoundryAgent:
        if intent in self._agents:
            return self._agents[intent]
        if self._credential is None:
            self._credential = DefaultAzureCredential()
        agent = FoundryAgent(
            project_endpoint=self._settings.foundry_project_endpoint,
            agent_name=self._agent_name_for(intent),
            agent_version=self._settings.foundry_agent_version,
            credential=self._credential,
        )
        self._agents[intent] = agent
        return agent

    async def run(self, intent: Intent, prompt: str) -> AgentInvocation:
        agent = self._get_or_create(intent)
        result = await agent.run(prompt)
        answer = getattr(result, "text", None) or str(result)
        return AgentInvocation(agent_name=self._agent_name_for(intent), answer=answer)

    async def close(self) -> None:
        for a in self._agents.values():
            close = getattr(a, "close", None)
            if close:
                try:
                    await close()
                except Exception:  # noqa: BLE001 - best-effort teardown
                    pass
        if self._credential is not None:
            await self._credential.close()


_pool: FoundryAgents | None = None


def get_foundry_agents(settings: Settings) -> FoundryAgents:
    global _pool
    if _pool is None:
        _pool = FoundryAgents(settings)
    return _pool


async def shutdown_foundry_agents() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
