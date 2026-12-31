#!/usr/bin/env bash
# ==============================================================================
# Uninstall Harvester External Storage Setup Backend Stack
# Usage:
#   ./scripts/uninstall-storage-setup.sh [--delete-crds]
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CRD_FILE="$ROOT_DIR/manifests/harvester-storage-setup-crds.yaml"
STACK_FILE="$ROOT_DIR/manifests/harvester-storage-setup-stack.yaml"

DELETE_CRDS="false"
if [[ "${1:-}" == "--delete-crds" ]]; then
  DELETE_CRDS="true"
fi

echo "Deleting storage-setup backend stack..."
sed \
  -e "s|__STORAGE_SERVICES_IMAGE__|placeholder|g" \
  -e "s|__STORAGE_OPERATOR_IMAGE__|placeholder|g" \
  -e "s|__STORAGE_PROBE_IMAGE__|placeholder|g" \
  "$STACK_FILE" | kubectl delete --ignore-not-found=true -f -

kubectl -n storage-system delete secret storage-report-tls --ignore-not-found=true
kubectl -n storage-system delete configmap storage-report-ca --ignore-not-found=true

if [[ "$DELETE_CRDS" == "true" ]]; then
  echo "Deleting CRDs (--delete-crds specified)..."
  kubectl delete --ignore-not-found=true -f "$CRD_FILE"
else
  echo "CRDs preserved. Pass --delete-crds to also remove StorageConnection/NodeStorageReport/StorageValidationRun CRDs."
fi

echo "Uninstall complete."
