# External Storage Setup 단일 이미지 빌드·배포 가이드 (방안 A)

Harvester UI Extension v1.9.1과 외장 스토리지 설정 백엔드(CRD 3종, 내부 Report Receiver, Aggregator, Node Agent DaemonSet, Validation Operator, Block Probe)를 **단일 GHCR 이미지(`ghcr.io/oshyuni93/harvester-ui-extension:v1.9.1`)** 하나로 통합 빌드·배포하는 가이드입니다.

## 1. 단일 이미지 내부 구조

`Dockerfile.example`이 `rancher/harvester:v1.9.1`(SLES 16.0 / SLE_BCI) 베이스 이미지에 Python 3.13 및 격리된 가상환경 2개를 내장합니다.

| 구성 요소 | 이미지 내 실행 경로 |
|---|---|
| `storage-report-receiver` (내부 ClusterIP HTTPS) | `/opt/storage-setup/services-venv/bin/uvicorn storage_setup.app:app ...` |
| `storage-aggregator` (`StorageConnection.status` 집계) | `/opt/storage-setup/services-venv/bin/python3 -m storage_setup.aggregator` |
| `storage-node-agent` (DaemonSet, `/sys`·`/proc` 수집) | `/opt/storage-setup/services-venv/bin/python3 -m storage_setup.collector ...` |
| `storage-validation-operator` (`StorageValidationRun` 컨트롤러) | `/opt/storage-setup/operator-venv/bin/python3 /opt/storage-setup/operator/controller.py` |
| `block_probe` (`ProvisionAttach` / `MultiNodeBlock` 검증 Pod) | `python3 /app/block_probe.py` |
| 자동 부트스트래퍼 (`kubectl` 불필요) | `/opt/storage-setup/operator-venv/bin/python3 /opt/storage-setup/bootstrap.py` |

## 2. 배포 방식 A: Harvester 단일 이미지 자동 배포 (권장)

1. `main` 브랜치에 push하거나 GitHub Actions `Dispatch Harvester-ui-extension image` 워크플로우를 실행하면 **`ghcr.io/oshyuni93/harvester-ui-extension:v1.9.1` 1개 이미지만** 빌드·푸시됩니다.
2. 클러스터의 `harvester` `apiserver` Deployment에 이 이미지를 적용하면 컨테이너 기동 시 `/usr/local/bin/apply-storage-setup.sh` → `/opt/storage-setup/bootstrap.py`가 백그라운드에서 자동 실행됩니다.
   - `manifests/harvester-storage-setup-crds.yaml` 적용 (CRD 3종)
   - 실행 중인 자기 자신(`apiserver` 컨테이너)의 불변 `imageID` (`ghcr.io/oshyuni93/harvester-ui-extension@sha256:<64hex>`) 자동 조회
   - `storage-system`, `storage-validation` 네임스페이스 생성 및 내부 통신용 자체 서명 CA(`storage-report-ca`)·서버 TLS 인증서(`storage-report-tls`) 최초 1회 자동 발급
   - 조회한 `@sha256:` self-digest를 `manifests/harvester-storage-setup-stack.yaml`에 주입해 4개 워크로드 자동 적용 (`PreflightReadOnly` 안전 기본값)

## 3. 배포 방식 B: `kubectl` 수동 배포 / 쓰기 검증 활성화 / 제거

```bash
# 1) 현재 실행 중인 harvester apiserver 이미지 digest를 자동 감지해 설치
./scripts/deploy-storage-setup.sh

# 2) 특정 단일 이미지 digest를 직접 지정해 설치
./scripts/deploy-storage-setup.sh \
  --image ghcr.io/oshyuni93/harvester-ui-extension@sha256:<64hex>

# 3) 전용 시험 StorageClass에 대해 ProvisionAttach / MultiNodeBlock 쓰기 검증 활성화
# (사전에 해당 StorageClass에 reclaimPolicy: Delete 및 storage.example.com/validation-enabled: "true" 설정 필요)
./scripts/deploy-storage-setup.sh \
  --enable-side-effects \
  --allow-storageclass unity-fc-validation

# 4) 제거 (기본은 CRD 보존, 완전 삭제 시 --delete-crds 추가)
./scripts/uninstall-storage-setup.sh
```

## 4. 배포 후 확인 및 기존 분리 패키지 정리

```bash
kubectl get crd | grep storage.example.com
kubectl -n storage-system get pods,svc
kubectl get nodestoragereports -o wide
```

- 이전에 생성되었던 별도 GHCR 패키지 3개(`harvester-ui-extension-storage-services`, `-storage-operator`, `-storage-probe`)는 더 이상 사용하지 않으므로 GitHub Packages 설정에서 삭제하셔도 됩니다.
