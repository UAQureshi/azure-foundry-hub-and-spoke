# Architecture & Patterns

## Pattern: Hub-and-Spoke (a.k.a. Orchestrator–Worker)

```
                    ┌──────────────────────────────────────────────┐
                    │            FastAPI "Agent Hub"               │
                    │           (Azure Container App)              │
                    │                                              │
  client ──x-api-key▶│  ① Compliance/PII  →  ② Profile/Memory  →   │
                    │  ③ Intent Router   →  ④ Orchestrator         │
                    │                              │               │
                    └──────────────────────────────┼───────────────┘
                                                   │  (Agent Framework → Foundry data plane)
              ┌────────────────────────┬───────────┴─────────┬───────────────────────────┐
              ▼                        ▼                     ▼
   ┌────────────────────┐   ┌────────────────────┐   ┌────────────────────┐
   │ retail-account-    │   │ retail-loans-      │   │ retail-fraud-      │
   │ transactions       │   │ credit             │   │ disputes           │   ← Azure AI
   │ (Prompt Agent)     │   │ (Prompt Agent)     │   │ (Prompt Agent)     │     Foundry
   └────────────────────┘   └────────────────────┘   └────────────────────┘     "spokes"
```

The **hub** owns the conversation, enforces policy, and decides routing; the
**spokes** are single-responsibility domain experts. The hub never lets a spoke
talk to another spoke — all control flow returns to the hub. This gives you:

- **Policy enforcement in one place** (PII redaction, auth, logging)
- **Deterministic routing** (no free-form agent-to-agent chatter = auditable)
- **Cheap spokes** (each is just a prompt + model deployment in Foundry)

Sub-patterns you'll recognise inside:

| Sub-pattern | Where |
|---|---|
| **Pre-processing pipeline** | Compliance → Profile → Router (sequential middleware) |
| **Intent-based dispatch** | `router.classify()` picks exactly one spoke |
| **Handoff (not swarm)** | Orchestrator hands off to *one* Foundry agent per turn |
| **Context augmentation** | Profile attaches customer tier + recent messages to the prompt |
| **Guardrails** | Regex PII redactor + per-spoke system-prompt rails (refuse out-of-scope) |

---

## What the Agent Hub (the Container App) is actually doing

For every `POST /chat`:

1. **Auth** — `x-api-key` dependency (`app/auth.py`).
2. **Compliance spoke** (`app/agents/compliance.py`) — regex-mask card / IBAN /
   email / phone into `[CARD_1]`, `[EMAIL_1]`, etc. Returns count + mapping.
3. **Profile spoke** (`app/agents/profile.py`) — in-memory `ProfileStore` keyed
   by `customer_id`; seeds tier (standard / premium / private); appends message
   to a 10-deep rolling window; emits a `context_block` string.
4. **Router spoke** (`app/agents/router.py`) — keyword/regex classifier →
   `Intent.{ACCOUNTS | LOANS | FRAUD | SMALLTALK}`.
5. **Orchestrator** (`app/agents/hub.py`) — builds the final prompt:

   ```
   {context_block}

   Customer question (PII redacted):
   {redacted_message}
   ```

   and calls the chosen Foundry agent via `FoundryAgents.run(intent, prompt)`.
6. **Telemetry** — wraps every step in an OpenTelemetry span
   (`agent.compliance`, `agent.profile`, `agent.router`, `agent.foundry`) with
   `gen_ai.*` attributes → App Insights.
7. **Fallback** — if the Foundry call throws, the hub returns a graceful
   human-escalation message and `routed_to="fallback"`.
8. Response includes `intent`, `routed_to`, `redactions`, per-hop timings, and
   the spoke's answer.

---

## What is implemented with the **Microsoft Agent Framework**

The runtime **invocation path** from the hub to each Foundry spoke. One file:

`app/agents/foundry_client.py`

```python
from agent_framework.foundry import FoundryAgent
from azure.identity.aio import DefaultAzureCredential

agent = FoundryAgent(
    project_endpoint=settings.foundry_project_endpoint,
    agent_name="retail-account-transactions",   # or loans / fraud
    agent_version="1",
    credential=DefaultAzureCredential(),
)
result = await agent.run(prompt)                 # ← returns the spoke's answer
```

`FoundryAgent` is the Agent Framework's production wrapper. It gives you:

- Middleware + telemetry layers (we emit OTel spans around it)
- Function-tool plumbing (not used here — our spokes are pure prompt agents)
- A single async `DefaultAzureCredential` reused across agents
- Typed options, streaming, cancellation

Everything else in the hub (router, compliance, profile, orchestrator) is
**plain FastAPI + Pydantic Python** — deliberately. You don't need an agent
framework to do keyword routing or regex masking; using it there would just add
weight without value.

---

## What is **declarative / defined in Azure AI Foundry**

The 3 **spokes** are *declarative*: they have **no code** — only a name, a
model, and a system prompt stored in the Foundry project. They are created via
the Azure AI Projects SDK:

`infra/create-foundry-agents.sh` →

```python
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition

client = AIProjectClient(
    endpoint=PROJECT_ENDPOINT,
    credential=DefaultAzureCredential(),
    allow_preview=True,
)

client.agents.create_version(
    agent_name="retail-account-transactions",
    definition=PromptAgentDefinition(
        model="gpt-4o-mini",
        instructions=open("infra/prompts/account-transactions.md").read(),
        temperature=0.2,
        top_p=0.9,
    ),
    description="Accounts & Transactions specialist",
)
```

The three declarative artefacts live in version-controlled Markdown:

| Foundry agent (name)               | Prompt file                                   |
|------------------------------------|-----------------------------------------------|
| `retail-account-transactions`      | `infra/prompts/account-transactions.md`       |
| `retail-loans-credit`              | `infra/prompts/loans-credit.md`               |
| `retail-fraud-disputes`            | `infra/prompts/fraud-disputes.md`             |

Each prompt defines the agent's **scope**, **style**, **hand-off rules**, and
**compliance rails** (e.g. "never ask for full PAN / CVV", "disclose APR is
indicative", "always advise contacting authorities if coerced"). Because they
are versioned (`agent_version=1`), you can deploy a new prompt as `v2` and flip
the hub's env var without touching code.

---

## One-liner mental model

> **Agent Hub (code, Microsoft Agent Framework) orchestrates and calls three
> *declarative* Foundry Prompt Agents (no code, just prompt + model) as
> specialist spokes.**
