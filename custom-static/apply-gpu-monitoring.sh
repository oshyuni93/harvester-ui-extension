#!/bin/bash
# ==============================================================================
# Infinitystack (Harvester) GPU Monitoring Auto-Deployment & Dynamic IP Sync Daemon
# ==============================================================================
(
  echo "[Infinitystack-GPU] Waiting for Kubernetes API availability..."
  max_retries=60
  count=0
  until kubectl get ns >/dev/null 2>&1 || [ $count -ge $max_retries ]; do
    sleep 5
    count=$((count+1))
  done

  if [ $count -ge $max_retries ]; then
    echo "[Infinitystack-GPU] Kubernetes API not available after $((max_retries*5)) seconds. Skipping auto-deploy."
    exit 1
  fi

  echo "[Infinitystack-GPU] Kubernetes API is ready. Cleaning up legacy resources..."

  # 이전 default 네임스페이스에 생성되었던 레거시 리소스 정리 (중복 스크랩 방지)
  kubectl delete servicemonitor vm-gpu-server-dcgm -n default 2>/dev/null || true
  kubectl delete service vm-gpu-server-dcgm -n default 2>/dev/null || true
  kubectl delete endpoints vm-gpu-server-dcgm -n default 2>/dev/null || true

  if [ -f /var/lib/harvester/manifests/harvester-gpu-monitoring-stack.yaml ]; then
    echo "[Infinitystack-GPU] Applying base monitoring stack manifests..."
    kubectl apply -f /var/lib/harvester/manifests/harvester-gpu-monitoring-stack.yaml
    echo "[Infinitystack-GPU] Base stack applied successfully."

    # Grafana pod 재시작하여 커스텀 대시보드 리로드
    echo "[Infinitystack-GPU] Rolling out restart for rancher-monitoring-grafana..."
    kubectl rollout restart deployment -n cattle-monitoring-system rancher-monitoring-grafana || true
  fi

  # ============================================================================
  # Dynamic GPU Auto-Discovery Function
  # 고정 IP 없이, 클러스터 내의 활성 GPU 가상머신 및 워커 노드를 실시간 감지합니다.
  # 1. KubeVirt VMI (Harvester GPU PCI Passthrough / vGPU)
  # 2. Kubernetes Nodes (RKE2/K3s 노드 중 nvidia.com/gpu 할당 노드)
  # 3. DCGM-Exporter Pods (클러스터 내부 데몬셋 파드)
  # ============================================================================
  discover_gpu_ips() {
    # 1. Harvester KubeVirt VMIs with GPU
    local vmi_ips=$(kubectl get vmi -A -o json 2>/dev/null | \
      grep -B 35 -A 35 '"hostDevices"' | \
      grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | \
      grep -vE '^(127\.|0\.|255\.)' | sort -u || true)

    # 2. Kubernetes Nodes with GPU (nvidia.com/gpu)
    local node_ips=$(kubectl get nodes -o json 2>/dev/null | \
      grep -B 30 -A 30 '"nvidia.com/gpu"' | \
      grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | \
      grep -vE '^(127\.|0\.|255\.)' | sort -u || true)

    # 3. DCGM Exporter Pods
    local pod_ips=$(kubectl get pods -A -l 'app in (nvidia-dcgm-exporter, dcgm-exporter)' -o jsonpath='{.items[*].status.podIP}' 2>/dev/null | \
      tr ' ' '\n' | grep -v '^$' || true)

    # Combine and validate
    echo -e "${vmi_ips}\n${node_ips}\n${pod_ips}" | grep -E '^([0-9]{1,3}\.){3}[0-9]{1,3}$' | sort -u
  }

  sync_endpoints() {
    local discovered=$(discover_gpu_ips)

    if [ -n "$discovered" ]; then
      local curr_endpoints=$(kubectl get endpoints -n cattle-monitoring-system vm-gpu-server-dcgm -o jsonpath='{.subsets[*].addresses[*].ip}' 2>/dev/null | tr ' ' '\n' | grep -v '^$' | sort -u || true)

      if [ "$discovered" != "$curr_endpoints" ]; then
        echo "[Infinitystack-GPU] Detected GPU IP change!"
        echo "[Infinitystack-GPU] Discovered IPs: $discovered"
        local addr_block=""
        for ip in $discovered; do
          addr_block="${addr_block}  - ip: ${ip}\n"
        done

        cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: Endpoints
metadata:
  name: vm-gpu-server-dcgm
  namespace: cattle-monitoring-system
  labels:
    app: vm-gpu-metrics
    release: rancher-monitoring
subsets:
- addresses:
$(echo -e "$addr_block")  ports:
  - name: gpu-metrics
    port: 9400
EOF
        echo "[Infinitystack-GPU] Endpoints vm-gpu-server-dcgm successfully synced."
      fi
    else
      echo "[Infinitystack-GPU] No GPU hosts discovered yet. Keeping existing endpoints."
    fi
  }

  # 즉시 1차 동적 IP 동기화 실행
  echo "[Infinitystack-GPU] Performing initial GPU IP discovery..."
  sync_endpoints

  # ============================================================================
  # Periodic Sync Loop
  # 가상머신이 재부팅되거나 재생성되어 IP가 바뀌어도 매 30초마다 자동 반영
  # ============================================================================
  echo "[Infinitystack-GPU] Starting periodic GPU IP discovery loop (interval: 30s)..."
  while true; do
    sleep 30
    sync_endpoints
  done
) &
