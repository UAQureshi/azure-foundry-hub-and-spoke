from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("HUB_API_KEY", "test-key")


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # Stub out the Foundry pool so tests don't need Azure creds.
    from app.agents import foundry_client
    from app.agents.foundry_client import AgentInvocation
    from app.models import Intent

    class _StubFoundry:
        async def run(self, intent: Intent, prompt: str) -> AgentInvocation:
            return AgentInvocation(agent_name=f"stub-{intent.value}", answer=f"ok:{intent.value}")

        async def close(self) -> None:  # pragma: no cover - not asserted
            return None

    def _stub_pool(settings):  # type: ignore[no-untyped-def]
        return _StubFoundry()

    monkeypatch.setattr(foundry_client, "get_foundry_agents", _stub_pool)

    from app.main import app

    with TestClient(app) as c:
        yield c


def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"


def test_chat_requires_api_key(client: TestClient) -> None:
    r = client.post("/chat", json={"customer_id": "cust-001", "message": "Hello"})
    assert r.status_code == 401


def test_chat_routes_accounts(client: TestClient) -> None:
    r = client.post(
        "/chat",
        json={"customer_id": "cust-001", "message": "What's my account balance?"},
        headers={"x-api-key": "test-key"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["intent"] == "accounts"
    assert body["routed_to"] == "stub-accounts"
    assert body["answer"] == "ok:accounts"
    assert any(h["agent"] == "compliance" for h in body["hops"])


def test_chat_pii_redaction(client: TestClient) -> None:
    r = client.post(
        "/chat",
        json={
            "customer_id": "cust-002",
            "message": "Please dispute the charge on 4111 1111 1111 1111",
        },
        headers={"x-api-key": "test-key"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["redactions"] >= 1
    assert body["intent"] == "fraud"
