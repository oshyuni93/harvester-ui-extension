#!/usr/bin/env bash
# ==============================================================================
# Standalone installer for Harvester External Storage Setup (Single-Image Mode)
# Usage:
#   # Auto-detect running Harvester apiserver immutable image@sha256 digest:
#   ./scripts/deploy-storage-setup.sh
#
#   # Or explicitly specify the single all-in-one image@sha256 digest:
#   ./scripts/deploy-storage-setup.sh \
#     --image ghcr.io/oshyuni93/harvester-ui-extension@sha256:<64hex>
#
# Optional flags:
#   --crds-only                     Apply CRDs only without deploying workloads
#   --enable-side-effects           Enable ProvisionAttach / MultiNodeBlock on operator
#   --allow-storageclass <name>     Explicit StorageClass for write validation (repeatable)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CRD_FILE="$ROOT_DIR/manifests/harvester-storage-setup-crds.yaml"
STACK_FILE="$ROOT_DIR/manifests/harvester-storage-setup-stack.yaml"

IMAGE_REF="${STORAGE_SETUP_IMAGE:-}"
CRDS_ONLY="false"
ENABLE_SIDE_EFFECTS="false"
EXTRA_ALLOW_CLASSES=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)
      IMAGE_REF="$2"
      shift 2
      ;;
    --crds-only)
      CRDS_ONLY="true"
      shift
      ;;
    --enable-side-effects)
      ENABLE_SIDE_EFFECTS="true"
      shift
      ;;
    --allow-storageclass)
      EXTRA_ALLOW_CLASSES+=("$2")
      shift 2
      ;;
    -h|--help)
      sed -n '2,18p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

echo "[1/4] Applying CRDs from $CRD_FILE..."
kubectl apply -f "$CRD_FILE"

if [[ "$CRDS_ONLY" == "true" ]]; then
  echo "CRDs applied (--crds-only). Skipping backend workloads."
  exit 0
fi

if [[ -z "$IMAGE_REF" ]]; then
  echo "Auto-detecting immutable image digest from harvester-system apiserver pod..."
  RAW_ID="$(kubectl -n harvester-system get pods -l app.kubernetes.io/name=harvester \
    -o jsonpath='{.items[0].status.containerStatuses[?(@.name=="apiserver")].imageID}' 2>/dev/null || true)"
  IMAGE_REF="${RAW_ID#docker-pullable://}"
  IMAGE_REF="${IMAGE_REF#docker://}"
  IMAGE_REF="${IMAGE_REF#containerd://}"
fi

if [[ ! "$IMAGE_REF" =~ ^[^[:space:]]+@sha256:[0-9a-f]{64}$ ]]; then
  echo "ERROR: --image must be an immutable image@sha256:<64hex> digest (resolved: '$IMAGE_REF')" >&2
  exit 1
fi

echo "Using single-image digest: $IMAGE_REF"

if [[ "$ENABLE_SIDE_EFFECTS" == "true" && ${#EXTRA_ALLOW_CLASSES[@]} -eq 0 ]]; then
  echo "ERROR: --enable-side-effects requires at least one explicit --allow-storageclass <test-sc-name>" >&2
  exit 1
fi

echo "[2/4] Ensuring namespaces and internal TLS certificates..."
kubectl create namespace storage-system --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace storage-validation --dry-run=client -o yaml | kubectl apply -f -

if ! kubectl -n storage-system get secret storage-report-tls >/dev/null 2>&1 || \
   ! kubectl -n storage-system get configmap storage-report-ca >/dev/null 2>&1; then
  TMP_TLS="$(mktemp -d)"
  trap 'rm -rf "$TMP_TLS"' EXIT

  cat > "$TMP_TLS/ext.cnf" <<'EOF'
[req]
distinguished_name = dn
req_extensions = v3_req
prompt = no

[dn]
CN = storage-report-receiver.storage-system.svc

[v3_req]
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:storage-report-receiver,DNS:storage-report-receiver.storage-system,DNS:storage-report-receiver.storage-system.svc,DNS:storage-report-receiver.storage-system.svc.cluster.local
EOF

  openssl genrsa -out "$TMP_TLS/ca.key" 2048 2>/dev/null
  openssl req -x509 -new -nodes -key "$TMP_TLS/ca.key" -sha256 -days 3650 \
    -subj "/CN=storage-setup-internal-ca" -out "$TMP_TLS/ca.crt" 2>/dev/null

  openssl genrsa -out "$TMP_TLS/tls.key" 2048 2>/dev/null
  openssl req -new -key "$TMP_TLS/tls.key" -out "$TMP_TLS/server.csr" -config "$TMP_TLS/ext.cnf" 2>/dev/null
  openssl x509 -req -in "$TMP_TLS/server.csr" -CA "$TMP_TLS/ca.crt" -CAkey "$TMP_TLS/ca.key" \
    -CAcreateserial -out "$TMP_TLS/tls.crt" -days 3650 -sha256 \
    -extensions v3_req -extfile "$TMP_TLS/ext.cnf" 2>/dev/null

  kubectl -n storage-system create configmap storage-report-ca \
    --from-file=ca.crt="$TMP_TLS/ca.crt" \
    --dry-run=client -o yaml | kubectl apply -f -

  kubectl -n storage-system create secret tls storage-report-tls \
    --cert="$TMP_TLS/tls.crt" --key="$TMP_TLS/tls.key" \
    --dry-run=client -o yaml | kubectl apply -f -

  rm -rf "$TMP_TLS"
  trap - EXIT
fi

echo "[3/4] Applying backend stack..."
sed -e "s|__STORAGE_SETUP_IMAGE__|${IMAGE_REF}|g" "$STACK_FILE" | kubectl apply -f -

if [[ "$ENABLE_SIDE_EFFECTS" == "true" ]]; then
  echo "Enabling --enable-side-effects on storage-validation-operator for classes: ${EXTRA_ALLOW_CLASSES[*]}..."
  ARGS_JSON='["--namespace=default,storage-validation","--allow-storageclass=*","--verifier-image='"${IMAGE_REF}"'","--enable-side-effects"'
  for sc in "${EXTRA_ALLOW_CLASSES[@]}"; do
    ARGS_JSON+=',"--allow-storageclass='"${sc}"'"'
  done
  ARGS_JSON+=']'
  kubectl -n storage-system patch deployment storage-validation-operator --type=json \
    -p "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/args\",\"value\":${ARGS_JSON}}]"
fi

echo "[4/4] Waiting for rollouts in storage-system..."
kubectl -n storage-system rollout status deployment/storage-report-receiver --timeout=120s
kubectl -n storage-system rollout status deployment/storage-aggregator --timeout=120s
kubectl -n storage-system rollout status daemonset/storage-node-agent --timeout=120s
kubectl -n storage-system rollout status deployment/storage-validation-operator --timeout=120s

echo "Done. Check reports with: kubectl get nodestoragereports"
