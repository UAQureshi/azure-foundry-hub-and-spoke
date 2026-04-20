#!/usr/bin/env bash
# Creates the three retail banking prompt agents in the Foundry project.
# Reads connection details from .deploy-state written by deploy.sh.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${HERE}/../.deploy-state"
[[ -f "$STATE" ]] || { echo "Missing .deploy-state — run ./infra/deploy.sh first." >&2; exit 1; }
# shellcheck disable=SC1090
. "$STATE"

log() { printf '\033[1;36m[agents]\033[0m %s\n' "$*" >&2; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/create.py" <<'PY'
import os, sys, pathlib, json
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition
from azure.identity import DefaultAzureCredential

endpoint = os.environ["PROJECT_ENDPOINT"]
model = os.environ["MODEL"]
prompts_dir = pathlib.Path(os.environ["PROMPTS_DIR"])

agents = [
    ("retail-account-transactions", "Accounts & Transactions specialist", prompts_dir / "account-transactions.md"),
    ("retail-loans-credit",         "Loans & Credit specialist",         prompts_dir / "loans-credit.md"),
    ("retail-fraud-disputes",       "Fraud & Disputes specialist",       prompts_dir / "fraud-disputes.md"),
]

client = AIProjectClient(endpoint=endpoint, credential=DefaultAzureCredential(), allow_preview=True)

for name, desc, prompt_path in agents:
    instructions = prompt_path.read_text()
    defn = PromptAgentDefinition(
        model=model,
        instructions=instructions,
        temperature=0.2,
        top_p=0.9,
    )
    try:
        v = client.agents.create_version(
            agent_name=name,
            definition=defn,
            description=desc,
        )
        print(f"OK  {name}: version={getattr(v, 'version', '?')}")
    except Exception as exc:  # noqa: BLE001
        print(f"ERR {name}: {exc}", file=sys.stderr)
        sys.exit(2)
PY

# Use the project venv python if available; fall back to python3.
PYBIN="$HERE/../.venv/bin/python"
[[ -x "$PYBIN" ]] || PYBIN=$(command -v python3)

log "Ensuring Python SDKs (azure-ai-projects, azure-identity) in $PYBIN …"
"$PYBIN" -m pip install --quiet 'azure-ai-projects>=2.1.0' 'azure-identity>=1.20.0' >/dev/null

PROJECT_ENDPOINT="$PROJECT_ENDPOINT" \
MODEL="$MODEL" \
PROMPTS_DIR="$HERE/prompts" \
"$PYBIN" "$TMP/create.py"

log "Refreshing Container App env vars with agent names…"
az containerapp update -g "$RG" -n "$CA_NAME" \
  --set-env-vars \
    "FOUNDRY_AGENT_ACCOUNTS=retail-account-transactions" \
    "FOUNDRY_AGENT_LOANS=retail-loans-credit" \
    "FOUNDRY_AGENT_FRAUD=retail-fraud-disputes" \
    "FOUNDRY_AGENT_VERSION=1" \
  --only-show-errors -o none

log "Done. Try:"
log "  curl -s https://$CA_FQDN/healthz"
log "  curl -s -X POST https://$CA_FQDN/chat -H 'x-api-key: $HUB_API_KEY' -H 'content-type: application/json' -d '{\"customer_id\":\"cust-001\",\"message\":\"What is my account balance?\"}' | jq ."
