# Multi-Agent Hub on FastAPI + Azure AI Foundry

Hub-and-spoke multi-agent demo for **retail banking**:

- **Hub** — Python FastAPI app on Azure Container Apps. In-process spokes for
  **Routing**, **Compliance / PII redaction**, **Customer Profile / Memory**.
- **Foundry spokes** — three *declarative* prompt agents on `gpt-4o-mini`:
  - `retail-account-transactions`
  - `retail-loans-credit`
  - `retail-fraud-disputes`

Stack: FastAPI · Pydantic v2 · Microsoft **Agent Framework** (`agent-framework`
+ `FoundryAgent`) · Azure AI Projects SDK · Azure Monitor OpenTelemetry · structlog.

See [`ARCHITECTURE.md`](./ARCHITECTURE.md) for the pattern, what the hub does,
and which parts are code vs. declarative.

---

## Prerequisites

- Python **3.11**
- Azure CLI logged in: `az login`
- An Azure subscription with quota for `gpt-4o-mini` in your target region
  (default `swedencentral`)
- `jq` (optional, for pretty curl output)
- Docker is **not** required — the build happens in ACR.

---

## 1. Local development

```bash
git clone <this repo> multiagentfastapi && cd multiagentfastapi
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
# edit .env — at a minimum set HUB_API_KEY; leave FOUNDRY_* empty for offline tests
pytest -q                        # 10 tests, no Azure needed (Foundry is stubbed)
uvicorn app.main:app --reload    # http://localhost:8000/docs
```

Useful endpoints while developing:

| Endpoint       | Purpose                       |
|----------------|-------------------------------|
| `/docs`        | Swagger UI                    |
| `/healthz`     | Liveness                      |
| `/readyz`      | Readiness (Foundry wiring)    |
| `POST /chat`   | Main endpoint (API-key gated) |

---

## 2. Deploy to Azure

Two scripts, both idempotent, both read/write `.deploy-state` at the repo root:

```bash
./infra/deploy.sh                  # provision + build + deploy the hub
./infra/create-foundry-agents.sh   # create the 3 Foundry prompt agents
```

`deploy.sh` performs (in the resource group `multi-agent-fastapi`, region
`swedencentral` by default):

1. Resource group
2. Log Analytics workspace + Application Insights
3. Key Vault (RBAC mode) + generates `hub-api-key` secret
4. Azure Container Registry (Basic)
5. Azure AI Services (AIServices kind) + enables `allowProjectManagement=true`
6. Foundry project under the AI Services account
7. `gpt-4o-mini` model deployment
8. Container Apps environment
9. `az acr build` → pushes the image
10. Container App `ca-agent-hub` with system-assigned MI, env vars, secrets
11. Role assignments on the MI: `AcrPull`, `Azure AI User`,
    `Cognitive Services User`, `Monitoring Metrics Publisher`

### Configurable env vars (all optional)

| Var             | Default                                        | Notes                               |
|-----------------|------------------------------------------------|-------------------------------------|
| `SUBSCRIPTION`  | `6fb2bb5c-87b6-454b-8c96-812dbfe80721`         | Your Azure subscription             |
| `RG`            | `multi-agent-fastapi`                          | Resource group                      |
| `LOCATION`      | `swedencentral`                                | Region                              |
| `MODEL`         | `gpt-4o-mini`                                  | Foundry model deployment            |
| `MODEL_VERSION` | `2024-07-18`                                   | Model version string                |
| `MODEL_CAPACITY`| `30`                                           | TPM capacity (×1000)                |
| `IMAGE_TAG`     | `v1`                                           | Tag for ACR image                   |

Example:

```bash
LOCATION=eastus2 MODEL=gpt-4o-mini ./infra/deploy.sh
```

### Re-deploy after code changes

```bash
./infra/deploy.sh                  # rebuilds image and rolls the Container App
# or skip the build step if the image is already up to date:
./infra/deploy.sh --skip-build
```

### Update an agent's system prompt

```bash
# edit infra/prompts/*.md
./infra/create-foundry-agents.sh   # creates a new version of each prompt agent
```

### Teardown

```bash
./infra/teardown.sh                # deletes the entire resource group
```

---

## 3. Testing the deployed hub

### 3a. Get the hub URL & API key

Both are written to `.deploy-state` by `deploy.sh`. Source it once per shell:

```bash
source .deploy-state
echo "Hub:     https://$CA_FQDN"
echo "API key: $HUB_API_KEY"
```

### 3b. Retrieve the API key later (authoritative source = Key Vault)

If you lost `.deploy-state`, or you're on a different machine:

```bash
# find the Key Vault in the RG
KV=$(az keyvault list -g multi-agent-fastapi --query "[0].name" -o tsv)

# read the API key (requires Key Vault Secrets User or Officer on $KV)
az keyvault secret show --vault-name "$KV" -n hub-api-key --query value -o tsv

# find the hub URL
az containerapp show -g multi-agent-fastapi -n ca-agent-hub \
  --query properties.configuration.ingress.fqdn -o tsv
```

If you get a Key Vault 403, grant yourself access:

```bash
ME=$(az ad signed-in-user show --query id -o tsv)
KV_ID=$(az keyvault show -g multi-agent-fastapi -n "$KV" --query id -o tsv)
az role assignment create --assignee "$ME" \
  --role "Key Vault Secrets User" --scope "$KV_ID"
# wait ~1–2 min for RBAC to propagate
```

### 3c. Try it

#### Using Swagger

1. Open `https://$CA_FQDN/docs`.
2. Click **Authorize** (top right) → **APIKeyHeader** → paste the key → **Authorize** → **Close**.
3. Expand `POST /chat` → **Try it out** → paste one of the payloads below → **Execute**.

#### Using curl

```bash
source .deploy-state
HUB="https://$CA_FQDN"

# health
curl -s "$HUB/healthz" | jq .

# accounts
curl -s -X POST "$HUB/chat" \
  -H "x-api-key: $HUB_API_KEY" -H 'content-type: application/json' \
  -d '{"customer_id":"cust-001","message":"What is my account balance?"}' | jq .

# loans
curl -s -X POST "$HUB/chat" \
  -H "x-api-key: $HUB_API_KEY" -H 'content-type: application/json' \
  -d '{"customer_id":"cust-002","message":"Indicative rates for refinancing a mortgage?"}' | jq .

# fraud — two PII items (card + email) will be redacted before the prompt hits Foundry
curl -s -X POST "$HUB/chat" \
  -H "x-api-key: $HUB_API_KEY" -H 'content-type: application/json' \
  -d '{"customer_id":"cust-003","message":"Suspicious 499 EUR charge on 4111 1111 1111 1111, email alice@example.com"}' | jq .
```

### 3d. Sample payloads

```json
{
  "customer_id": "cust-001",
  "message": "What is my current balance and when will my next statement arrive?"
}
```
```json
{
  "customer_id": "cust-002",
  "message": "I want to refinance my 220000 EUR mortgage over 20 years. What rates and documents should I expect?",
  "session_id": "demo-01"
}
```
```json
{
  "customer_id": "cust-003",
  "message": "I lost my card this morning, please block it and dispute any recent charges."
}
```

### 3e. Response shape

```jsonc
{
  "answer": "…",                           // spoke's final answer
  "intent": "accounts | loans | fraud | smalltalk",
  "routed_to": "retail-account-transactions | retail-loans-credit | retail-fraud-disputes | fallback",
  "session_id": "sess-…",
  "redactions": 2,                         // number of PII tokens masked
  "hops": [                                // per-spoke timings in ms
    {"agent":"compliance","duration_ms":0,"summary":"redactions=2"},
    {"agent":"profile",   "duration_ms":0,"summary":"profile loaded"},
    {"agent":"router",    "duration_ms":0,"intent":"fraud","summary":"intent=fraud"},
    {"agent":"foundry",   "duration_ms":5593,"intent":"fraud","summary":"retail-fraud-disputes"}
  ]
}
```

---

## 4. Observability

Live-tail structured logs from the Container App (JSON; `trace_id` and
`span_id` are injected by structlog):

```bash
az containerapp logs show -g multi-agent-fastapi -n ca-agent-hub --follow --tail 50
```

Application Insights → `appi-maf` → **Transaction search** or **Application map**
shows per-request spans:

```
POST /chat
 ├─ agent.compliance
 ├─ agent.profile
 ├─ agent.router        (attr: intent=…)
 └─ agent.foundry       (attrs: gen_ai.system=azure-ai-foundry,
                                gen_ai.request.model=gpt-4o-mini)
      └─ HTTP POST …services.ai.azure.com/api/projects/…
```

---

## 5. Rotate the API key

```bash
NEW=$(openssl rand -hex 24)
KV=$(az keyvault list -g multi-agent-fastapi --query "[0].name" -o tsv)
az keyvault secret set --vault-name "$KV" -n hub-api-key --value "$NEW" -o none
az containerapp update -g multi-agent-fastapi -n ca-agent-hub \
  --set-env-vars "HUB_API_KEY=secretref:hub-api-key" -o none   # triggers new revision
sed -i.bak "s/^HUB_API_KEY=.*/HUB_API_KEY=$NEW/" .deploy-state && rm -f .deploy-state.bak
```

---

## 6. Folder layout

```
app/
  main.py              FastAPI app + lifespan + OTel bootstrap
  config.py            pydantic-settings
  telemetry.py         Azure Monitor OTel + structlog
  auth.py              x-api-key dependency
  models.py            Pydantic v2 request/response schemas
  api/
    chat.py            POST /chat
    health.py          /healthz, /readyz
  agents/
    hub.py             Orchestrator — the hub
    router.py          Intent classifier
    compliance.py      PII redactor
    profile.py         In-memory customer profile/memory
    foundry_client.py  FoundryAgent wrapper (Microsoft Agent Framework)

infra/
  deploy.sh                   az-CLI provisioning + build + deploy (idempotent)
  create-foundry-agents.sh    creates the 3 Foundry prompt agents
  teardown.sh                 deletes the resource group
  prompts/                    system prompts for each Foundry spoke

tests/                        pytest (router, PII, chat API with stubbed Foundry)
ARCHITECTURE.md               pattern, hub responsibilities, code vs declarative
```

---

## 7. Troubleshooting

- **`/chat` returns 500 `fallback`** — the Container App MI may not yet have
  Foundry data-plane permissions (propagation can take ~3 min). Re-run the
  `az role assignment create` commands in `deploy.sh` and wait.
- **`create-foundry-agents.sh` returns `PermissionDenied`** — your *user*
  account also needs `Azure AI User` / `Azure AI Project Manager` on the
  AI Services account:
  ```bash
  AI=$(az cognitiveservices account list -g multi-agent-fastapi --query "[0].id" -o tsv)
  ME=$(az ad signed-in-user show --query id -o tsv)
  az role assignment create --assignee "$ME" --role "Azure AI User" --scope "$AI"
  az role assignment create --assignee "$ME" --role "Azure AI Project Manager" --scope "$AI"
  # wait 2–3 min
  ```
- **`401 Unauthorized` on `/chat`** — missing or wrong `x-api-key`; re-fetch
  from Key Vault (see §3b).
- **`allowProjectManagement` error creating the project** — the account must
  be patched after creation; `deploy.sh` already does this via `az rest patch`.
