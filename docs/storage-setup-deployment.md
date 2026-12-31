# External Storage Setup 백엔드 빌드·배포 가이드 (2차)

Harvester UI Extension v1.9.1에 통합된 **외장 스토리지 설정 UI(방안 1: Steve Store 직결)** 와 연동되는 클러스터 백엔드(CRD 3종, 내부 Report Receiver, Aggregator, Node Agent DaemonSet, Validation Operator)의 빌드 및 배포 방법입니다.

## 1. 구성 요소 및 GHCR 이미지

`.github/workflows/build-image.yml` 실행 시 GHCR(`ghcr.io`)에 아래 4개 이미지가 순차적으로 빌드·푸시됩니다.

| 이미지 | 빌드 컨텍스트 / Dockerfile | 역할 |
|---|---|---|
| `ghcr.io/<repo>-storage-services:v1.9.1` | `storage-setup-backend/services/Dockerfile` | ① `storage-report-receiver` (내부 ClusterIP HTTPS, Agent 보고 수신 전용)<br>② `storage-aggregator` (`StorageConnection.status` 집계)<br>③ `storage-node-agent` (DaemonSet, `/sys`·`/proc` 읽기 전용 수집) |
| `ghcr.io/<repo>-storage-operator:v1.9.1` | `storage-setup-backend/operator/Dockerfile` | `storage-validation-operator` (`StorageValidationRun` 컨트롤러) |
| `ghcr.io/<repo>-storage-probe:v1.9.1` | `storage-setup-backend/operator/Dockerfile.probe` | `ProvisionAttach` / `MultiNodeBlock` 시 4096 byte raw Block 검증 Pod |
| `ghcr.io/<repo>:v1.9.1` | `Dockerfile.example` | 위 3개 이미지의 불변 `@sha256:...` digest를 `build-arg`로 주입한 Harvester 올인원 이미지 |

> **참고 (GHCR 접근 권한)**: GHCR 패키지가 Private인 경우, 클러스터 노드에서 pull할 수 있도록 패키지를 Public으로 설정하거나 `storage-system` 네임스페이스 ServiceAccount에 `imagePullSecrets`를 추가해야 합니다.

## 2. 배포 방식 A: Harvester 올인원 이미지 자동 배포 (권장)

1. `main` 브랜치에 push하거나 GitHub Actions에서 `Dispatch Harvester-ui-extension & Storage Setup images` 워크플로우를 수동 실행(`workflow_dispatch`)합니다.
2. 생성된 `ghcr.io/<repo>:v1.9.1` 이미지를 Harvester `apiserver` Deployment에 적용하면, 컨테이너 기동 시 `custom-static/apply-storage-setup.sh`가 자동으로 아래 작업을 수행합니다.
   - `manifests/harvester-storage-setup-crds.yaml` 적용 (CRD 3종)
   - `storage-system`, `storage-validation` 네임스페이스 생성
   - 내부 통신용 자체 서명 CA(`ConfigMap/storage-report-ca`) 및 서버 TLS 인증서(`Secret/storage-report-tls`) 최초 1회 자동 발급
   - 불변 `@sha256:` digest가 주입된 `manifests/harvester-storage-setup-stack.yaml` 적용

## 3. 배포 방식 B: `kubectl` 수동 배포 / 제거

Harvester 이미지를 교체하지 않고 백엔드만 별도로 배포할 때는 `scripts/deploy-storage-setup.sh`를 사용합니다.

```bash
# 1) 읽기 전용 안전 기본값(PreflightReadOnly)으로 설치
./scripts/deploy-storage-setup.sh \
  --services-image ghcr.io/<owner>/<repo>-storage-services@sha256:<64hex> \
  --operator-image ghcr.io/<owner>/<repo>-storage-operator@sha256:<64hex> \
  --probe-image    ghcr.io/<owner>/<repo>-storage-probe@sha256:<64hex>

# 2) 전용 시험 StorageClass에 대해 ProvisionAttach / MultiNodeBlock 쓰기 검증 활성화 시
# (사전에 해당 StorageClass에 reclaimPolicy: Delete 및 storage.example.com/validation-enabled: "true" 설정 필요)
./scripts/deploy-storage-setup.sh \
  --services-image ghcr.io/<owner>/<repo>-storage-services@sha256:<64hex> \
  --operator-image ghcr.io/<owner>/<repo>-storage-operator@sha256:<64hex> \
  --probe-image    ghcr.io/<owner>/<repo>-storage-probe@sha256:<64hex> \
  --enable-side-effects \
  --allow-storageclass unity-fc-validation

# 3) 제거 (기본은 CRD 보존, 완전 삭제 시 --delete-crds 추가)
./scripts/uninstall-storage-setup.sh
```

## 4. 배포 후 확인 명령

```bash
# 1. CRD 등록 확인
kubectl get crd | grep storage.example.com

# 2. storage-system 워크로드 상태 확인
kubectl -n storage-system get pods,svc

# 3. 노드별 NodeStorageReport 자동 수집 확인 (약 30초 이내 생성)
kubectl get nodestoragereports -o wide
```

이후 Harvester UI `고급 > 외장 스토리지 설정` 화면을 새로고침하면 상단의 CRD 미설치 배너가 사라지고, 연결 프로필 생성·노드 진단·사전 점검(`PreflightReadOnly`)이 즉시 활성화됩니다.
