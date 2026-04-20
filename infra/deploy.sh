#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Provision all Azure resources for the multi-agent FastAPI demo.
#
# Usage:
#   ./infra/deploy.sh [--skip-build]
#
# Requires: az CLI logged in to the right tenant, `jq`.
# Idempotent where possible (uses `az X create` with existence checks).
# -----------------------------------------------------------------------------
set -euo pipefail

SUBSCRIPTION="${SUBSCRIPTION:-6fb2bb5c-87b6-454b-8c96-812dbfe80721}"
RG="${RG:-multi-agent-fastapi}"
LOCATION="${LOCATION:-swedencentral}"
PREFIX="${PREFIX:-maf}"
MODEL="${MODEL:-gpt-4o-mini}"
MODEL_VERSION="${MODEL_VERSION:-2024-07-18}"
MODEL_CAPACITY="${MODEL_CAPACITY:-30}"
IMAGE_TAG="${IMAGE_TAG:-v1}"
SKIP_BUILD=0
[[ "${1:-}" == "--skip-build" ]] && SKIP_BUILD=1

# Deterministic short suffix per subscription+RG so re-runs hit the same names.
SUFFIX="$(printf '%s-%s' "$SUBSCRIPTION" "$RG" | shasum | cut -c1-6)"

AI_NAME="ai-${PREFIX}-${SUFFIX}"
PROJECT_NAME="proj-${PREFIX}"
LAW_NAME="log-${PREFIX}"
APPI_NAME="appi-${PREFIX}"
KV_NAME="kv${PREFIX}${SUFFIX}"                   # <=24, no hyphens near start
ACR_NAME="cr${PREFIX}${SUFFIX}"                  # alnum only
CAE_NAME="cae-${PREFIX}"
CA_NAME="ca-agent-hub"
IMAGE_NAME="agent-hub"

STATE_FILE="$(dirname "$0")/../.deploy-state"
touch "$STATE_FILE"

log() { printf '\033[1;36m[deploy]\033[0m %s\n' "$*" >&2; }

log "Subscription: $SUBSCRIPTION"
az account set --subscription "$SUBSCRIPTION" >/dev/null

log "Ensuring resource group $RG ($LOCATION)"
az group create -n "$RG" -l "$LOCATION" -o none

# ---------- Log Analytics + App Insights ----------
log "Log Analytics: $LAW_NAME"
az monitor log-analytics workspace create \
  -g "$RG" -n "$LAW_NAME" -l "$LOCATION" --only-show-errors -o none
LAW_ID=$(az monitor log-analytics workspace show -g "$RG" -n "$LAW_NAME" --query id -o tsv)
LAW_CLIENT_ID=$(az monitor log-analytics workspace show -g "$RG" -n "$LAW_NAME" --query customerId -o tsv)
LAW_KEY=$(az monitor log-analytics workspace get-shared-keys -g "$RG" -n "$LAW_NAME" --query primarySharedKey -o tsv)

log "Application Insights: $APPI_NAME"
az monitor app-insights component create \
  -g "$RG" -a "$APPI_NAME" -l "$LOCATION" \
  --workspace "$LAW_ID" --only-show-errors -o none
APPI_CONN=$(az monitor app-insights component show -g "$RG" -a "$APPI_NAME" --query connectionString -o tsv)

# ---------- Key Vault ----------
log "Key Vault: $KV_NAME"
az keyvault create -g "$RG" -n "$KV_NAME" -l "$LOCATION" \
  --enable-rbac-authorization true --only-show-errors -o none 2>/dev/null || \
  log "  (Key Vault already exists, continuing)"

# Grant current user Secrets Officer so we can set secrets.
ME_OID=$(az ad signed-in-user show --query id -o tsv)
KV_ID=$(az keyvault show -g "$RG" -n "$KV_NAME" --query id -o tsv)
az role assignment create --assignee "$ME_OID" \
  --role "Key Vault Secrets Officer" --scope "$KV_ID" --only-show-errors -o none || true

# Wait for RBAC propagation.
log "Waiting for Key Vault RBAC propagation…"
for _ in $(seq 1 24); do
  if az keyvault secret list --vault-name "$KV_NAME" --maxresults 1 -o none 2>/dev/null; then
    break
  fi
  sleep 5
done

# Hub API key
if ! az keyvault secret show --vault-name "$KV_NAME" -n hub-api-key -o none 2>/dev/null; then
  HUB_KEY=$(openssl rand -hex 24)
  az keyvault secret set --vault-name "$KV_NAME" -n hub-api-key --value "$HUB_KEY" -o none
  log "Generated hub-api-key in Key Vault"
else
  log "hub-api-key already exists in Key Vault"
fi
HUB_KEY=$(az keyvault secret show --vault-name "$KV_NAME" -n hub-api-key --query value -o tsv)

# ---------- Container Registry ----------
log "ACR: $ACR_NAME"
az acr create -g "$RG" -n "$ACR_NAME" -l "$LOCATION" --sku Basic --admin-enabled false \
  --only-show-errors -o none
ACR_LOGIN_SERVER=$(az acr show -g "$RG" -n "$ACR_NAME" --query loginServer -o tsv)

# ---------- Azure AI Services (Foundry) ----------
log "Azure AI Services (Foundry hub): $AI_NAME"
az cognitiveservices account create \
  -g "$RG" -n "$AI_NAME" -l "$LOCATION" \
  --kind AIServices --sku S0 \
  --custom-domain "$AI_NAME" \
  --assign-identity \
  --yes --only-show-errors -o none

# Foundry projects require allowProjectManagement=true on the account.
log "Enabling allowProjectManagement on $AI_NAME"
AI_ID=$(az cognitiveservices account show -g "$RG" -n "$AI_NAME" --query id -o tsv)
az rest --method patch \
  --uri "https://management.azure.com${AI_ID}?api-version=2025-06-01" \
  --body '{"properties":{"allowProjectManagement":true}}' \
  --only-show-errors -o none

AI_ENDPOINT=$(az cognitiveservices account show -g "$RG" -n "$AI_NAME" --query properties.endpoint -o tsv)

log "Model deployment: $MODEL"
az cognitiveservices account deployment create \
  -g "$RG" -n "$AI_NAME" --deployment-name "$MODEL" \
  --model-name "$MODEL" --model-version "$MODEL_VERSION" --model-format OpenAI \
  --sku-name "GlobalStandard" --sku-capacity "$MODEL_CAPACITY" \
  --only-show-errors -o none 2>/dev/null || log "  (deployment exists or not allowed — check portal)"

# Foundry project
log "Foundry project: $PROJECT_NAME"
az rest --method put \
  --uri "https://management.azure.com${AI_ID}/projects/${PROJECT_NAME}?api-version=2025-06-01" \
  --body "{\"location\":\"$LOCATION\",\"identity\":{\"type\":\"SystemAssigned\"},\"properties\":{}}" \
  --only-show-errors -o none

PROJECT_ENDPOINT="${AI_ENDPOINT%/}/api/projects/${PROJECT_NAME}"
log "Project endpoint: $PROJECT_ENDPOINT"

# ---------- Container Apps Environment ----------
log "Container Apps environment: $CAE_NAME"
az containerapp env create \
  -g "$RG" -n "$CAE_NAME" -l "$LOCATION" \
  --logs-workspace-id "$LAW_CLIENT_ID" --logs-workspace-key "$LAW_KEY" \
  --only-show-errors -o none

# ---------- Build & push image ----------
if [[ $SKIP_BUILD -eq 0 ]]; then
  log "Building image via ACR: $IMAGE_NAME:$IMAGE_TAG"
  az acr build -r "$ACR_NAME" -t "${IMAGE_NAME}:${IMAGE_TAG}" \
    "$(dirname "$0")/.." -o none
fi
IMAGE_URI="${ACR_LOGIN_SERVER}/${IMAGE_NAME}:${IMAGE_TAG}"

# ---------- Container App ----------
log "Container App: $CA_NAME"
if az containerapp show -g "$RG" -n "$CA_NAME" -o none 2>/dev/null; then
  az containerapp update -g "$RG" -n "$CA_NAME" --image "$IMAGE_URI" -o none
else
  az containerapp create \
    -g "$RG" -n "$CA_NAME" \
    --environment "$CAE_NAME" \
    --image "$IMAGE_URI" \
    --target-port 8000 --ingress external \
    --min-replicas 1 --max-replicas 3 \
    --cpu 0.5 --memory 1Gi \
    --system-assigned \
    --registry-server "$ACR_LOGIN_SERVER" --registry-identity system \
    --secrets "hub-api-key=$HUB_KEY" "appi-conn=$APPI_CONN" \
    --env-vars \
        "HUB_API_KEY=secretref:hub-api-key" \
        "APPLICATIONINSIGHTS_CONNECTION_STRING=secretref:appi-conn" \
        "FOUNDRY_PROJECT_ENDPOINT=$PROJECT_ENDPOINT" \
        "FOUNDRY_MODEL_DEPLOYMENT=$MODEL" \
        "FOUNDRY_AGENT_ACCOUNTS=retail-account-transactions" \
        "FOUNDRY_AGENT_LOANS=retail-loans-credit" \
        "FOUNDRY_AGENT_FRAUD=retail-fraud-disputes" \
        "FOUNDRY_AGENT_VERSION=1" \
        "OTEL_SERVICE_NAME=agent-hub" \
    --only-show-errors -o none
fi

CA_MI=$(az containerapp show -g "$RG" -n "$CA_NAME" --query identity.principalId -o tsv)

log "Role assignments (MI: $CA_MI)"
# AcrPull so the container app can pull via MI
az role assignment create --assignee "$CA_MI" --role "AcrPull" \
  --scope "$(az acr show -g "$RG" -n "$ACR_NAME" --query id -o tsv)" --only-show-errors -o none || true
# Azure AI User — lets MI invoke Foundry agents
az role assignment create --assignee "$CA_MI" --role "Azure AI User" \
  --scope "$AI_ID" --only-show-errors -o none || true
# Also grant on project scope (belt + braces)
az role assignment create --assignee "$CA_MI" --role "Azure AI User" \
  --scope "${AI_ID}/projects/${PROJECT_NAME}" --only-show-errors -o none || true
# Cognitive Services User for model inference permissions
az role assignment create --assignee "$CA_MI" --role "Cognitive Services User" \
  --scope "$AI_ID" --only-show-errors -o none || true
# Monitoring Metrics Publisher for App Insights
az role assignment create --assignee "$CA_MI" --role "Monitoring Metrics Publisher" \
  --scope "$(az monitor app-insights component show -g "$RG" -a "$APPI_NAME" --query id -o tsv)" \
  --only-show-errors -o none || true

CA_FQDN=$(az containerapp show -g "$RG" -n "$CA_NAME" --query properties.configuration.ingress.fqdn -o tsv)

# ---------- Persist state ----------
cat > "$STATE_FILE" <<EOF
SUBSCRIPTION=$SUBSCRIPTION
RG=$RG
LOCATION=$LOCATION
AI_NAME=$AI_NAME
PROJECT_NAME=$PROJECT_NAME
PROJECT_ENDPOINT=$PROJECT_ENDPOINT
MODEL=$MODEL
APPI_CONN=$APPI_CONN
KV_NAME=$KV_NAME
ACR_NAME=$ACR_NAME
ACR_LOGIN_SERVER=$ACR_LOGIN_SERVER
CA_NAME=$CA_NAME
CA_FQDN=$CA_FQDN
HUB_API_KEY=$HUB_KEY
EOF

log "------------------------------------------------------------"
log "Done."
log "Hub URL:        https://$CA_FQDN"
log "Project:        $PROJECT_ENDPOINT"
log "API key (x-api-key): $HUB_KEY"
log "------------------------------------------------------------"
log "Next: ./infra/create-foundry-agents.sh"
