#!/bin/bash
# ==============================================================================
# Infinitystack (Harvester) External Storage Setup Auto-Deployment Script
# - Applies CRDs (StorageConnection, NodeStorageReport, StorageValidationRun)
# - Provisions internal self-signed TLS CA/cert for Node Agent -> Report Receiver
# - Applies storage-setup backend stack when immutable @sha256 image digests are set
# ==============================================================================
(
  echo "[Infinitystack-StorageSetup] Waiting for Kubernetes API availability..."
  max_retries=60
  count=0
  until kubectl get ns >/dev/null 2>&1 || [ $count -ge $max_retries ]; do
    sleep 5
    count=$((count+1))
  done

  if [ $count -ge $max_retries ]; then
    echo "[Infinitystack-StorageSetup] Kubernetes API not available after $((max_retries*5)) seconds. Skipping auto-deploy."
    exit 1
  fi

  CRD_FILE="/var/lib/harvester/manifests/harvester-storage-setup-crds.yaml"
  STACK_FILE="/var/lib/harvester/manifests/harvester-storage-setup-stack.yaml"

  if [ -f "$CRD_FILE" ]; then
    echo "[Infinitystack-StorageSetup] Applying Storage Setup CRDs..."
    kubectl apply -f "$CRD_FILE"
  else
    echo "[Infinitystack-StorageSetup] CRD file not found: $CRD_FILE"
    exit 1
  fi

  is_pinned_digest() {
    echo "$1" | grep -Eq '^[^[:space:]]+@sha256:[0-9a-f]{64}$'
  }

  if ! is_pinned_digest "${STORAGE_SERVICES_IMAGE:-}" || \
     ! is_pinned_digest "${STORAGE_OPERATOR_IMAGE:-}" || \
     ! is_pinned_digest "${STORAGE_PROBE_IMAGE:-}"; then
    echo "[Infinitystack-StorageSetup] CRDs applied. Skipping workload deploy because immutable @sha256 image digests are not baked into this image."
    echo "[Infinitystack-StorageSetup] Set STORAGE_SERVICES_IMAGE, STORAGE_OPERATOR_IMAGE, STORAGE_PROBE_IMAGE or run scripts/deploy-storage-setup.sh."
    exit 0
  fi

  kubectl create namespace storage-system --dry-run=client -o yaml | kubectl apply -f -
  kubectl create namespace storage-validation --dry-run=client -o yaml | kubectl apply -f -

  # Generate internal TLS CA and server cert for storage-report-receiver if absent
  if ! kubectl -n storage-system get secret storage-report-tls >/dev/null 2>&1 || \
     ! kubectl -n storage-system get configmap storage-report-ca >/dev/null 2>&1; then
    if ! command -v openssl >/dev/null 2>&1; then
      echo "[Infinitystack-StorageSetup] openssl not found; cannot auto-generate internal TLS certs. Create storage-report-tls Secret and storage-report-ca ConfigMap manually."
      exit 1
    fi

    echo "[Infinitystack-StorageSetup] Generating internal TLS CA and certificate for storage-report-receiver..."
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

  if [ -f "$STACK_FILE" ]; then
    echo "[Infinitystack-StorageSetup] Applying Storage Setup backend stack..."
    sed \
      -e "s|__STORAGE_SERVICES_IMAGE__|${STORAGE_SERVICES_IMAGE}|g" \
      -e "s|__STORAGE_OPERATOR_IMAGE__|${STORAGE_OPERATOR_IMAGE}|g" \
      -e "s|__STORAGE_PROBE_IMAGE__|${STORAGE_PROBE_IMAGE}|g" \
      "$STACK_FILE" | kubectl apply -f -
    echo "[Infinitystack-StorageSetup] Storage Setup stack applied successfully."
  fi
) &
