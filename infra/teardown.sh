#!/usr/bin/env bash
# Deletes the resource group. Irreversible.
set -euo pipefail
SUBSCRIPTION="${SUBSCRIPTION:-6fb2bb5c-87b6-454b-8c96-812dbfe80721}"
RG="${RG:-multi-agent-fastapi}"
az account set --subscription "$SUBSCRIPTION"
echo "About to delete resource group $RG in $SUBSCRIPTION."
read -r -p "Type the RG name to confirm: " confirm
[[ "$confirm" == "$RG" ]] || { echo "Aborted."; exit 1; }
az group delete -n "$RG" --yes --no-wait
echo "Delete submitted."
