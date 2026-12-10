# Infinitystack v1.8.2 UI 빌드 및 커스터마이징 시나리오

> **기준 원본:** `harvester-ui-extension-v1.8.2-origin` (`@rancher/shell@3.0.12-rc.1`)  
> **커스텀 대상:** `harvester-ui-extension-v1.8.2-custom`  
> **원본 문서:** `Infinitystack-v1.8.2 UI Build Scenario-20261015-v1.10.4.docx`  
> **정리 기준:** 실제 `v1.8.2-origin` ↔ `v1.8.2-custom` diff 검증 결과를 반영하여 최신화함 (보안상 GitHub PAT 및 KubeConfig 인증서/토큰은 마스킹 처리)

---

## 목차

- [0. Origin vs Custom 변경 내역 총괄 요약](#0-origin-vs-custom-변경-내역-총괄-요약)
  - [0.1 수정 및 추가된 파일 전체 목록](#01-수정-및-추가된-파일-전체-목록)
  - [0.2 `@rancher/shell` 패치 대상 파일 목록 (`patches/@rancher+shell+3.0.12-rc.1.patch`)](#02-ranchershell-패치-대상-파일-목록-patchesranchershell3012-rc1patch)
  - [0.3 DOCX 원문 대비 실제 `v1.8.2-custom` 코드 차이점 (현행화 내역)](#03-docx-원문-대비-실제-v182-custom-코드-차이점-현행화-내역)
- [1. Harvester & Rancher Support Matrix](#1-harvester--rancher-support-matrix)
- [2. Requirement](#2-requirement)
- [3. WSL(Windows Subsystem for Linux) 구성](#3-wslwindows-subsystem-for-linux-구성)
- [4. Infinitystack UI 개발 환경 구성](#4-infinitystack-ui-개발-환경-구성)
- [5. Infinitystack 개발 서버 환경 구성](#5-infinitystack-개발-서버-환경-구성)
- [6. Locale 추가 (한국어)](#6-locale-추가-한국어)
- [7. InfinityStack 커스터마이징](#7-infinitystack-커스터마이징)
- [8. Infinitystack UI 빌드](#8-infinitystack-ui-빌드)
- [9. `harvester-ui-extension` Chart 만들기](#9-harvester-ui-extension-chart-만들기)
- [10. Infinitystack ISO 빌드 및 배포](#10-infinitystack-iso-빌드-및-배포)
- [11. Helm Upgrade 및 `kubectl patch` 방식 패치](#11-helm-upgrade-및-kubectl-patch-방식-패치)
- [12. Trouble-Shooting & Bug-Fix (참고)](#12-trouble-shooting--bug-fix-참고)
- [13. GPU 성능 측정항목 표현](#13-gpu-성능-측정항목-표현)

---

## 0. Origin vs Custom 변경 내역 총괄 요약

`harvester-ui-extension-v1.8.2-origin` 기준으로 `harvester-ui-extension-v1.8.2-custom`에 반영된 모든 코드/리소스 변경 내역입니다.

### 0.1 수정 및 추가된 파일 전체 목록

#### A. 루트 설정 · 빌드 · CI/CD · 패치

| 구분 | 경로 | 변경 내용 |
|---|---|---|
| 수정 | `.eslintignore` | `pkg/ko-locale/index.ts` 추가 (TypeScript/ESLint 충돌 회피) |
| 수정 | `package.json` | `scripts.postinstall: "patch-package"`, `devDependencies`에 `patch-package (^8.0.1)`, `postinstall-postinstall (^2.1.0)` 추가 |
| 수정 | `yarn.lock` | `package.json` 의존성 동기화 |
| 신규 | `patches/@rancher+shell+3.0.12-rc.1.patch` | `node_modules/@rancher/shell` 커스터마이징 패치 (총 33개 파일) |
| 신규 | `Dockerfile.example` | `node:24-alpine` 빌드 → `rancher/harvester:v1.8.2` 기반 UI/favicon/docs/GPU 모니터링 스택 통합 이미지 빌드 |
| 신규 | `.github/workflows/build-image.yml` | `main` push/PR 시 `ghcr.io/<repo>:v1.8.2` Docker 이미지 자동 빌드/푸시 워크플로우 |

> **참고:** `v1.8.2-custom`에는 불필요한 중첩 디렉토리 `.github/workflows/workflows`가 남아 있으며, 상위 버전 이식 시 제외하는 것을 권장합니다.

#### B. `pkg/harvester/` 소스 수정 및 추가 (수정 15개, 신규 1개)

| 구분 | 경로 | 관련 섹션 | 변경 요약 |
|---|---|---|---|
| 수정 | `pkg/harvester/package.json` | 7.1 | `description`, `display-name: Infinitystack`, `icon` URL 변경 (`version: 1.8.2`, `rancher-version: >= 2.14.0-0`) |
| 수정 | `pkg/harvester/icon.svg` | 7.2 | Infinitystack 브랜드 아이콘으로 교체 |
| 수정 | `pkg/harvester/components/SettingList.vue` | 6.1 | `i18n/current` 기반 동적 `t()` computed 적용 (언어 변경 시 즉시 반영) |
| 수정 | `pkg/harvester/components/HarvesterUpgrade.vue` | 7.5 | 대시보드 Upgrade 버튼 `v-if="false"`로 강제 숨김 |
| 수정 | `pkg/harvester/components/novnc/NovncConsole.vue` | 7.8 | `rfb.scaleViewport = true`, `.novnc-console`(90%), `.novnc-view` 스타일 최적화 |
| 수정 | `pkg/harvester/components/novnc/NovncConsoleWrapper.vue` | 7.8 | `.vm-console` `height: 90%`, `grid-template-rows: 30px 1fr`, `#141419` 다크 배경 적용 |
| 수정 | `pkg/harvester/pages/c/_cluster/console/_uid/vnc.vue` | 7.8 | `<style lang="scss" scoped>` `.novnc-wrapper` (`100vh x 100vw`, 다크 배경) 적용 |
| 수정 | `pkg/harvester/pages/c/_cluster/index.vue` | 7.1 | 라우트 `product` 및 템플릿 텍스트 `Infinitystack`으로 변경 |
| 수정 | `pkg/harvester/pages/c/_cluster/brand/index.vue` | 7.1 | `uiPLSetting.value === 'Harvester'` → `'Infinitystack'`, 기본 `uiFaviconSetting.value = '/favicon.ico'` |
| 수정 | `pkg/harvester/config/harvester-cluster.js` | 6.5 | `'PCI Devices'` → `labelKey: 'harvester.tab.pciDevices'`, `'Add-ons'` → `labelKey: 'harvester.tab.addOns'` |
| 수정 | `pkg/harvester/mixins/harvester-vm/impl.js` | 7.7 | `getInterfaceNamesFromSpec()`, `buildNetworkConfig()` 추가 (`dhcp4: true, dhcp6: false`) |
| 수정 | `pkg/harvester/mixins/harvester-vm/index.js` | 7.7 | cloud-init `userDataDoc`에 `network` 섹션 동적 삽입 |
| 수정 | `pkg/harvester/detail/kubevirt.io.virtualmachine/index.vue` | 13.1 | GPU 할당 감지(`hasGpuDevices`) 및 `[가상 머신 GPU 측정항목]` Grafana 탭 추가 |
| 수정 | `pkg/harvester/list/harvesterhci.io.dashboard.vue` | 13.2 | 상단 GPU 할당 게이지(`HardwareResourceGauge`) 및 하단 `[GPU 측정항목]` Grafana 탭 추가 |
| 수정 | `pkg/harvester/l10n/en-us.yaml` | 6.2, 13.2 | `Harvester` → `Infinitystack` 문구 변경, `addOns`, `gpuMetrics` 키 추가 |
| 신규 | `pkg/harvester/l10n/ko-kr.yaml` | 6.2, 13.2 | Harvester 한국어 번역 파일 (2,247라인, `gpuMetrics` 키 포함) |

#### C. 신규 추가 디렉토리

| 경로 | 관련 섹션 | 주요 구성 및 용도 |
|---|---|---|
| `pkg/ko-locale/` | 6.2 | 한국어 로케일 확장 패키지 (`index.ts`, `package.json`, `ko-locale.svg`, `l10n/ko-kr.yaml` 등 8개 파일) |
| `custom-static/` | 7.1, 7.4, 13.4 | `favicon.ico`, `favicon.png`, `docs/`(MKDocs 빌드 정적 HTML), `apply-gpu-monitoring.sh`(GPU 자동 배포 및 동적 IP 동기화 데몬) |
| `manifests/` | 13.3 | `harvester-gpu-monitoring-stack.yaml`(Service/Endpoints/ServiceMonitor/ConfigMap 2종), `harvester-vm-gpu-detail.json`, `nvidia-dcgm-custom.json` |
| `mkdocs/` | 7.4, 12.3 | `mkdocs/user/mkdocs.yml` 및 사용자 가이드 마크다운 원본 |

---

### 0.2 `@rancher/shell` 패치 대상 파일 목록 (`patches/@rancher+shell+3.0.12-rc.1.patch`)

총 33개 파일이 패치로 관리됩니다.

1. **코드 · 설정 · 번역 (11개)**
   - `node_modules/@rancher/shell/store/i18n.js` — 기본 로케일 `ko-kr`, 사용 가능 로케일 `['ko-kr', 'en-us']`
   - `node_modules/@rancher/shell/store/prefs.js` — `LOCALE` 기본값 `'ko-kr'`
   - `node_modules/@rancher/shell/pages/prefs.vue` — 사용자 환경설정에서 언어 선택 UI 상시 노출
   - `node_modules/@rancher/shell/pages/auth/login.vue` — 로그인 화면 `!isHarvester` 조건 제거하여 언어 선택기 노출
   - `node_modules/@rancher/shell/pages/auth/setup.vue` — EULA `<t k="setup.eula" :raw="false">`로 링크 렌더링 비활성화
   - `node_modules/@rancher/shell/components/nav/Header.vue` — 상단 헤더에 `Docs` 버튼(`/dashboard/docs/index.html`) 추가
   - `node_modules/@rancher/shell/config/private-label.js` — `STANDARD_VENDOR = 'Infinitystack'`, `getVendor()`, `setTitle()` 수정
   - `node_modules/@rancher/shell/public/index.html` — `<title>Infinitystack</title>`
   - `node_modules/@rancher/shell/assets/brand/suse/metadata.json` — SUSE 커스텀 배너/로그인 메타데이터 제거 (`{"hasStylesheet": "true"}`)
   - `node_modules/@rancher/shell/assets/translations/en-us.yaml` — `locale.ko-kr: 한국어` 추가
   - `node_modules/@rancher/shell/assets/translations/ko-kr.yaml` — Rancher Shell + Harvester 병합 한국어 번역 파일

2. **브랜드 · 이미지 · Favicon 에셋 (22개)**
   - `assets/brand/{csp,federal,suse}/{,dark/}rancher-logo.svg` (6개)
   - `assets/brand/harvester/favicon.png` (1개)
   - `assets/images/pl/{,dark/}{banner,login-landscape,rancher-logo}.svg` (6개)
   - `assets/images/pl/{decoration-ground,error-desert-landscape,harvester,setup-step-one,sunglasses}.svg` (5개)
   - `assets/images/pl/harvester.png` (1개)
   - `assets/images/providers/harvester.svg` (1개)
   - `static/favicon.ico`, `static/favicon.png` (2개)

---

### 0.3 DOCX 원문 대비 실제 `v1.8.2-custom` 코드 차이점 (현행화 내역)

| 항목 | DOCX 원문 기재 | 실제 `v1.8.2-custom` 구현 |
|---|---|---|
| Node.js 버전 | 3.4절 `v20.17.0`, 8.6절 `node:20` | `.nvmrc`: `24`, `Dockerfile.example`: `FROM node:24-alpine` (`>= 24.0.0` 필수) |
| `@rancher/shell` 패치명 | `patches/@rancher+shell+3.0.2-rc.6.patch` | `patches/@rancher+shell+3.0.12-rc.1.patch` |
| `patch-package` 버전 | `^8.0.0` | `^8.0.1` |
| `pkg/harvester/package.json` | `version: "1.5.1"`, `rancher-version: ">= 2.11.0-0"` | `version: "1.8.2"`, `rancher-version: ">= 2.14.0-0"` |
| `pkg/ko-locale/index.ts` | `plugin.addLocale('ko-kr', '한국어');` 활성 | 주석 처리(`//plugin.addLocale(...)`), 실제 한국어는 `pkg/harvester/l10n/ko-kr.yaml` + `@rancher/shell` 패치로 동작 |
| `ko-kr.yaml` GPU 키 | `pkg/harvester/l10n/ko-kr.yaml`에만 기재 | `pkg/harvester/l10n/ko-kr.yaml`에 `gpuMetrics` 존재 (`pkg/ko-locale/l10n/ko-kr.yaml`에는 미포함) |
| Web VNC 높이/너비 | `NovncConsole.vue` / `NovncConsoleWrapper.vue` `100%` | 실제 커스텀 코드는 `.novnc-console` `height: 90%; width: 90%;`, `.vm-console` `height: 90%;` |
| 자동 업그레이드 비활성화 | 12.2절 `HarvesterUpgrade.vue` + `harvesterhci.io.setting.vue` | 실제 코드는 `HarvesterUpgrade.vue`만 수정 (`harvesterhci.io.setting.vue` 미수정) |
| `scripts/build-embedded` | `VERSION="v1.7.1"`, `DIR="v1.7.1"` 수정 기재 | 원본 유지 (`dist/latest.tar.gz` 생성 후 `Dockerfile.example`에서 `/tmp/v1.8.2.tar.gz`로 복사) |
| `Dockerfile.example` | `favicon.ico/png`, `docs` 복사 중심 | `NODE_OPTIONS="--max-old-space-size=8192"`, `img/favicon.*.png` 및 `harvester.*.png` 일괄 덮어쓰기, GPU 매니페스트·스크립트 포함 |
| `apply-gpu-monitoring.sh` | 정적 매니페스트 1회 적용 및 Grafana 재시작 | 레거시 `default` 리소스 정리 + **KubeVirt VMI / GPU Node / DCGM Pod 동적 IP 탐색 & 30초 주기 Endpoints 동기화 데몬**으로 고도화 |

---

## 1. Harvester & Rancher Support Matrix

| Harvester Version | Rancher Version | Harvester Node Driver Supported K8S Versions |
|---|---|---|
| **v1.8.2** | **v2.14.3** | RKE2 v1.33, v1.34, v1.35 |
| v1.8.1 | v2.14.3 | RKE2 v1.33, v1.34, v1.35 |
| v1.7.1 | v2.13.2 | RKE2 v1.32, v1.33, v1.34 |
| v1.7.0 | v2.11.0 | RKE2 v1.32, v1.33, v1.34 |
| v1.5.1 | v2.11.0 | RKE1 & RKE2 v1.30, v1.31, v1.32 |
| v1.5.0 | v2.11.0 | RKE1 & RKE2 v1.30, v1.31, v1.32 |
| v1.4.2 | v2.8.12, v2.9.5, v2.9.6, v2.10.1, **v2.10.2** | RKE1 & RKE2 v1.27, v1.28, v1.29, v1.30, v1.31 |
| v1.4.1 | v2.8.11, v2.8.12, v2.9.5, v2.9.6, v2.10.1, **v2.10.2** | RKE1 & RKE2 v1.27, v1.28, v1.29, v1.30, v1.31 |
| v1.4.0 | v2.7.15, v2.7.16, v2.7.17, v2.8.8, v2.8.9, v2.9.2, **v2.9.3** | RKE1 & RKE2 v1.27, v1.28, v1.29, v1.30 |

> Harvester와 Rancher 간의 공식 지원 매트릭스는 릴리즈 시점에 최신 문서 확인이 필요합니다.

---

## 2. Requirement

> Harvester v1.6.1 이상부터는 네이티브 Windows 개발 환경을 지원하지 않습니다. (Linux 또는 macOS 필수, Windows에서는 WSL 사용)

| 구분 | 종류 | 버전 |
|---|---|---|
| **OS** | Linux or macOS (WSL2) | Ubuntu 24.04 |
| **SW** | Node.js | `24.19.0` (최소 `v24.0.0` 이상, `.nvmrc`: `24`) |
| | Yarn | `1.22.22` (v1 Classic) |
| | npm | `11.2.0` |
| **Rancher** | Dashboard / Server | `v2.14.3` |
| **Harvester** | Dashboard (`harvester-ui-extension`) | `v1.8.2` |
| | Server | `v1.8.2` (원문 표기 `v1.8.1`, `Dockerfile.example` 베이스 `rancher/harvester:v1.8.2`) |

---

## 3. WSL(Windows Subsystem for Linux) 구성

Windows 환경에서 개발하기 위해 WSL을 구성합니다.

1. **Windows 기능 켜기/끄기**에서 아래 두 항목을 활성화하고 재부팅합니다.
   - `Linux용 Windows 하위 시스템`
   - `가상 머신 플랫폼`
2. PowerShell에서 WSL 및 Ubuntu 배포판을 설치합니다.
   ```powershell
   wsl --install
   wsl --install -d Ubuntu-24.04
   ```
   > 설치가 진행되지 않고 커서가 멈춘 경우 Microsoft Store에서 Ubuntu(22.04/24.04 LTS) 또는 Windows Subsystem for Linux를 수동 설치합니다.
3. 설치 완료 후 `wsl` 명령으로 Ubuntu 셸을 실행합니다.

### 3.1 NVM 기반 설치 및 환경 변수 저장

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.1/install.sh | bash
```

### 3.2 `.bashrc` 실행을 통한 환경 변수 현행화

```bash
source ~/.bashrc
```

### 3.3 사용 가능한 Node 버전 목록 확인

```bash
nvm list-remote
```

### 3.4 NVM을 통한 특정 버전의 Node.js 설치

```bash
# Harvester UI Extension v1.8.2는 Node.js >= 24.0.0 필요
nvm install v24.19.0
# (참고: DOCX 원문은 구버전 기준 nvm install v20.17.0으로 표기)
```

### 3.5 설치된 Node.js 버전 확인

```bash
nvm list
node -v
```

### 3.6 npm을 통한 Yarn 설치

```bash
npm install --global yarn
```

### 3.7 npm 특정 버전으로 업그레이드

```bash
npm install -g npm@11.2.0
```

---

## 4. Infinitystack UI 개발 환경 구성

Infinitystack `v1.8.2`의 UI는 `harvester-ui-extension` `v1.8.2`를 커스터마이징하여 구성합니다.

### 4.1 Git 특정 태그/브랜치 버전 Clone

```bash
git clone -b v1.8.2 https://github.com/harvester/harvester-ui-extension.git
cd harvester-ui-extension
```

### 4.2 Yarn을 이용한 의존성 설치

```bash
yarn install
# 또는 엔진 버전 체크 무시 시
yarn install --ignore-engines
```

### 4.3 Harvester Server Container를 위한 Docker 설치 (Skip 가능)

```bash
sudo apt install docker.io
```

### 4.4 Harvester 서버 이미지 Pull (Skip 가능)

Infinitystack이 구성하는 Harvester는 K3s/Helm 기반 배포이지만, 로컬 개발 테스트 용도로 Docker 이미지를 Pull할 수 있습니다.

```bash
sudo docker pull rancher/harvester:v1.8.2
```

### 4.5 일반 유저의 Docker 실행 권한 부여

```bash
# docker 그룹 존재 확인
getent group docker

# docker 그룹이 없으면 생성
sudo groupadd docker

# 일반 유저(ubuntu / 현재 사용자)를 docker 그룹에 추가 (로그아웃 후 재로그인 필요)
sudo usermod -aG docker ubuntu
sudo usermod -aG docker $USER

# docker 서비스 재시작
sudo service docker restart
# 또는 snap 사용 시: snap services docker

# 적용 확인
ls -l /var/run/docker.sock
```

---

## 5. Infinitystack 개발 서버 환경 구성

### 5.1 Harvester Server 시작 (Skip 가능)

로컬 Docker로 별도 Harvester Server를 구동할 경우의 예시입니다. (Harvester API의 KubeConfig 및 TLS 인증서 필요)

```bash
docker run -d --privileged --restart=unless-stopped \
  -v /home/ubuntu/.kube/config:/root/k3s.yaml \
  -v /home/ubuntu/rancher/rke2/server/tls:/root/certs \
  -e KUBECONFIG=/root/k3s.yaml \
  -e NAMESPACE=harvester-system \
  -p 8443:8443 \
  ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2
```

### 5.2 Infinitystack Dashboard 시작 및 API Endpoint 연결

Harvester v1.5.x 이상부터는 `harvester-ui-extension` 구조를 사용하며, 개발 환경에서는 아래와 같이 개발 서버를 실행합니다.

```bash
RANCHER_ENV=harvester API=https://<harvester-api-server-ip> yarn dev
# 예시
RANCHER_ENV=harvester API=https://192.168.100.10 yarn dev
```

정상 컴파일 시 다음과 같이 로컬/네트워크 바인딩 주소가 출력됩니다.
- Local: `https://localhost:8005/`
- Network: `https://<local-ip>:8005/`

### 5.3 Infinitystack Dashboard 웹 접근

브라우저에서 `https://localhost:8005`로 접속하여 커스터마이징 결과를 확인합니다.

---

## 6. Locale 추가 (한국어)

### 6.1 한국어 버전 디폴트 LOCALE 변경

1. **`node_modules/@rancher/shell/store/i18n.js`**  
   최초 기동 시 기본 언어를 한국어(`ko-kr`)로 설정하고, 선택 가능 언어를 `ko-kr`, `en-us`로 제한합니다.
   ```js
   // import en from '@shell/assets/translations/en-us.yaml';
   import ko from '@shell/assets/translations/ko-kr.yaml';

   // const DEFAULT_LOCALE = 'en-us';
   const DEFAULT_LOCALE = 'ko-kr';

   export const state = function() {
     // const available = [DEFAULT_LOCALE, 'zh-hans'];
     const available = [DEFAULT_LOCALE, 'en-us'];

     const out = {
       default:      DEFAULT_LOCALE,
       selected:     null,
       previous:     null,
       available,
       translations: { [DEFAULT_LOCALE]: ko },
     };
     ...
   };
   ```

2. **`node_modules/@rancher/shell/store/prefs.js`**  
   쿠키 기반 기본 Locale 값을 `'ko-kr'`로 변경합니다.
   ```js
   // export const LOCALE = create('locale', 'en-us', { asCookie });
   export const LOCALE = create('locale', 'ko-kr', { asCookie });
   ```

3. **`pkg/harvester/components/SettingList.vue`**  
   일부 UI에서 로케일이 동적으로 갱신되지 않고 캐시되는 문제를 해결하기 위해 `t()` computed가 `currentLocale`을 명시적으로 전달하도록 수정합니다.
   ```js
   computed: {
     ...mapGetters({ currentLocale: 'i18n/current' }),
     t() {
       // Force t function to be reactive to locale changes
       // Pass current locale explicitly to bypass cache issues
       const tFunc = this.$store.getters['i18n/t'];
       return (key, args, language) => {
         // Always use current locale to ensure fresh translations
         return tFunc(key, args, this.currentLocale());
       };
     }
   },
   ```

### 6.2 한글 적용 `pkg` 구성 및 번역 파일 관리

1. **Rancher Locale 플러그인 구조 참고 (`pkg/ko-locale/`)**
   ```bash
   git clone https://github.com/rancher/ui-plugin-examples.git
   ```
   `ui-plugin-examples/pkg/uk-locale/` 구조를 참고하여 `pkg/ko-locale/` 폴더를 구성합니다.
   ```text
   pkg/ko-locale/
   ├── README.md
   ├── babel.config.js
   ├── index.ts
   ├── ko-locale.svg
   ├── l10n/
   │   └── ko-kr.yaml
   ├── package.json
   ├── tsconfig.json
   └── vue.config.js
   ```
   > **참고 (`v1.8.2-custom` 실제 상태):** `pkg/ko-locale/index.ts`의 `plugin.addLocale('ko-kr', '한국어')`는 주석 처리되어 있으며, 실제 런타임 한국어 번역은 `pkg/harvester/l10n/ko-kr.yaml`과 `@rancher/shell` 패치(`assets/translations/ko-kr.yaml`, `assets/translations/en-us.yaml`의 `locale.ko-kr: 한국어`)를 통해 적용됩니다.

2. **YAML 번역 파일 작성 시 주의사항**
   - 스마트 따옴표(`“XXX”`, `‘XXX’`) 사용 불가 → 반드시 ASCII 따옴표(`'...'`, `"..."`) 사용.
   - Rancher Shell 번역과 Harvester 번역(`pkg/harvester/l10n/en-us.yaml` → `ko-kr.yaml`)이 상호 작용하므로 누락 없이 병합 관리해야 합니다.
   - (참고) Longhorn UI는 Ember.js 기반이므로 별도 `en-us.yaml` 리소스가 없어 소스에서 직접 수정해야 합니다.

3. **번역 파일 배치 및 영문 제품명 수정**
   - `node_modules/@rancher/shell/assets/translations/ko-kr.yaml`: 완성된 한글 로케일 파일 배치 (패치에 포함)
   - `node_modules/@rancher/shell/assets/translations/en-us.yaml`: `locale.ko-kr: 한국어` 항목 추가
   - `pkg/harvester/l10n/ko-kr.yaml`: Harvester 전용 한글 번역 파일 추가 (`gpuMetrics` 포함)
   - `pkg/harvester/l10n/en-us.yaml`: `Harvester` 제품명 문구를 `Infinitystack`으로 일괄 변경 (`harvester.productLabel: 'Infinitystack'`, `dashboard.header: "Infinitystack Cluster: {cluster}"` 등) 및 `harvester.tab.addOns: Add-ons` 추가

4. **사용자 환경설정에서 언어 선택 UI 노출 (`node_modules/@rancher/shell/pages/prefs.vue`)**
   기존 `v-if="hasMultipleLocales && !isHarvester"` 조건을 제거하여 Harvester(Infinitystack) 환경에서도 언어를 선택할 수 있도록 수정합니다.
   ```html
   <!-- Language -->
   <div class="mt-10 mb-10">
     <h4 v-t="'prefs.language'" />
     <div class="row">
       <div class="col span-4">
         <LocaleSelector data-testid="prefs__languageSelector" />
       </div>
     </div>
   </div>
   ```

5. **로그인 화면에서 Locale 선택기 노출 (`node_modules/@rancher/shell/pages/auth/login.vue`)**
   기존 `&& !isHarvester` 조건을 제거합니다.
   ```html
   <div
     v-if="showLocaleSelector && hasMultipleLocales"
     class="locale-selector"
   >
     <LocaleSelector
       :style="localeSelectorStyle"
       mode="login"
     />
   </div>
   ```
   > v1.7.1 이후부터 Home 화면에서는 별도 Locale 선택기가 제공되지 않습니다.

### 6.3 `patch-package`로 `@rancher/shell` 패치 적용

`node_modules/@rancher/shell` 수정 내용은 `yarn install` / `yarn build` 시 초기화되므로 `patch-package`로 영속화합니다.

```bash
# 설치
yarn add patch-package postinstall-postinstall --dev

# 패치 생성 (v1.8.2 기준 patches/@rancher+shell+3.0.12-rc.1.patch 생성)
npx patch-package @rancher/shell
```

`package.json`에 `postinstall` 스크립트 및 `devDependencies`를 확인합니다.
```json
{
  "scripts": {
    "postinstall": "patch-package"
  },
  "devDependencies": {
    "patch-package": "^8.0.1",
    "postinstall-postinstall": "^2.1.0"
  }
}
```

### 6.4 TypeScript / ESLint 충돌 회피

`.eslintignore` 파일 하단에 아래 경로를 추가합니다.
```text
pkg/ko-locale/index.ts
```

### 6.5 Manual Locale 수정 (`pkg/harvester/config/harvester-cluster.js`)

하드코딩된 메뉴 라벨을 i18n 키(`labelKey`)로 전환합니다.
```js
virtualType({
  // label:    'PCI Devices',
  labelKey: 'harvester.tab.pciDevices',
  group:    'advanced',
  ...
});

virtualType({
  // label:    'Add-ons',
  labelKey: 'harvester.tab.addOns',
  group:    'advanced',
  ...
});
```

---

## 7. InfinityStack 커스터마이징

### 7.1 브라우저 Tab Title, Favicon 및 제품명 브랜딩 수정

1. **`node_modules/@rancher/shell/public/index.html`**
   ```html
   <title>Infinitystack</title>
   ```

2. **`node_modules/@rancher/shell/config/private-label.js`**
   ```js
   const STANDARD_VENDOR = 'Infinitystack';
   ...
   export function getVendor() {
     if (vendor === 'Harvester')
       return STANDARD_VENDOR;
     ...
   }

   export function setTitle() {
     const v = getVendor();

     if (v === 'Infinitystack' || v === 'Harvester') {
       const ico = require(`~shell/assets/images/pl/harvester.png`);

       document.title = 'Infinitystack';
       const link = document.createElement('link');
       ...
     }
   }
   ```

3. **`pkg/harvester/pages/c/_cluster/index.vue`**
   ```vue
   <script>
   import { PRODUCT_NAME } from '../../../config/harvester';
   import { HCI } from '../../../types';

   export default {
     beforeCreate() {
       this.$router.replace({
         name:   `${ PRODUCT_NAME }-c-cluster-resource`,
         params: {
           ...this.$router.currentRoute.params,
           product:  `Infinitystack`,
           resource: HCI.DASHBOARD
         }
       });
     }
   };
   </script>

   <template>
     <div>
       This is Infinitystack Dashboard.
     </div>
   </template>
   ```

4. **`pkg/harvester/pages/c/_cluster/brand/index.vue`**
   ```js
   // Harvester인 경우 uiPLSetting.value를 Infinitystack으로 변경
   if (hash.uiPLSetting && hash.uiPLSetting.value === 'Harvester') {
     hash.uiPLSetting.value = 'Infinitystack';
   }
   if (!hash.uiFaviconSetting.value) {
     hash.uiFaviconSetting.value = '/favicon.ico';
   }
   ```

5. **`pkg/harvester/package.json`**
   ```json
   {
     "name": "harvester",
     "description": "Barastack UI Extension for Infinitystack",
     "version": "1.8.2",
     "private": false,
     "rancher": {
       "annotations": {
         "catalog.cattle.io/display-name": "Infinitystack",
         "catalog.cattle.io/kube-version": ">= 1.16.0-0",
         "catalog.cattle.io/rancher-version": ">= 2.14.0-0",
         "catalog.cattle.io/ui-extensions-version": ">= 3.0.0 < 4.0.0"
       }
     },
     "icon": "https://raw.githubusercontent.com/oshyuni93/harvester-ui-extension/main/pkg/harvester/icon.svg"
   }
   ```

6. **Favicon 덮어쓰기 및 `custom-static/` 보관**
   빌드 시 덮어쓰기 누락을 방지하기 위해 `node_modules/@rancher/shell/static/`과 별도 `custom-static/` 폴더에 모두 보관합니다.
   - `node_modules/@rancher/shell/static/favicon.ico`, `favicon.png`
   - `custom-static/favicon.ico`, `custom-static/favicon.png`

### 7.2 InfinityStack 수정된 이미지 파일 적용

아래 경로의 브랜드/로고/배경 에셋을 Infinitystack 전용 이미지로 교체한 뒤 `npx patch-package @rancher/shell`로 패치에 반영합니다.
- `pkg/harvester/icon.svg`
- `node_modules/@rancher/shell/assets/brand/` (`csp`, `federal`, `harvester`, `suse` 하위 로고/파비콘 및 `suse/metadata.json`)
- `node_modules/@rancher/shell/assets/images/pl/` (`banner.svg`, `login-landscape.svg`, `rancher-logo.svg`, `dark/*`, `decoration-ground.svg`, `error-desert-landscape.svg`, `harvester.{png,svg}`, `setup-step-one.svg`, `sunglasses.svg`)
- `node_modules/@rancher/shell/assets/images/providers/harvester.svg`

### 7.3 Infinitystack 환경설정(UI)에서 브랜딩 적용

배포 후에도 제품명이나 Favicon이 캐시/설정값으로 인해 미반영된 경우, 웹 UI의 **`고급 > 설정 > UI > branding`**(또는 좌측 브랜딩 메뉴)에서 개인 라벨(`Infinitystack`) 및 사용자 지정 파비콘을 직접 업로드하여 적용할 수 있습니다.

### 7.4 MKDocs 온라인 매뉴얼 적용

1. **`mkdocs/user/mkdocs.yml`** 작성 (Material 테마, `language: ko`, `docs_dir: docs`, `site_dir: site`, 10개 챕터 `nav` 구성).
2. 정적 HTML 빌드 및 `custom-static/docs`로 복사:
   ```bash
   cd mkdocs/user
   source venv/bin/activate
   mkdocs build
   cd ../..
   mkdir -p custom-static/docs
   cp -r mkdocs/user/site/* custom-static/docs/
   ```
3. 상단 헤더에 `Docs` 링크 추가 (**`node_modules/@rancher/shell/components/nav/Header.vue`**):
   ```html
   <div class="header-buttons" style="margin-left: 10px;">
     <a
       href="/dashboard/docs/index.html"
       target="_blank"
       class="btn header-btn role-tertiary"
       style="display: flex; align-items: center; text-decoration: none; font-weight: 500;"
     >
       Docs
     </a>
   </div>
   ```
   수정 후 `npx patch-package @rancher/shell` 실행 필수.

### 7.5 Upgrade 메뉴 삭제

백엔드의 `upgrade-checker-enabled` 값과 무관하게 UI 대시보드에서 업그레이드 버튼이 노출되지 않도록 **`pkg/harvester/components/HarvesterUpgrade.vue`**에서 `v-if="false"`로 변경합니다.

```html
<!--
<button
  v-if="versionOptions.length && !isUpgradeInProgress"
  type="button"
  class="btn bg-warning btn-sm"
  @click="open"
>
  <t k="harvester.upgradePage.upgrade" />
</button>
-->
<button
  v-if="false"
  type="button"
  class="bg-warning btn-sm btn"
  @click="open"
>
  <t k="harvester.upgradePage.upgrade" />
</button>
```

### 7.6 최종 사용자 동의(EULA) URL 링크 삭제

**`node_modules/@rancher/shell/pages/auth/setup.vue`**에서 `setup.eula` i18n 키의 HTML `<a>` 태그가 렌더링되지 않도록 `:raw="false"`로 변경합니다.

```html
<div class="checkbox pt-10 eula">
  <Checkbox
    id="checkbox-eula"
    v-model:value="eula"
    data-testid="setup-agreement"
  >
    <template #label>
      <t
        k="setup.eula"
        :raw="false"
        :name="productName"
      />
    </template>
  </Checkbox>
</div>
```

### 7.7 DHCP IPv6 비활성화 (VM `cloud-init` 네트워크 동적 주입)

가상머신 생성 시 DHCPv4/DHCPv6가 동시에 활성화되어 IPv4 통신 장애가 발생하는 현상을 방지하기 위해 `cloud-init`에 `dhcp4: true, dhcp6: false` 네트워크 설정을 동적으로 추가합니다.

1. **`pkg/harvester/mixins/harvester-vm/impl.js`**
   ```js
   // 네트워크 인터페이스 이름 추출 함수
   export function getInterfaceNamesFromSpec(spec) {
     const interfaces = spec?.template?.spec?.domain?.devices?.interfaces || [];

     return interfaces.map((i) => i.name);
   }

   // cloud-init network 섹션 생성 함수
   export function buildNetworkConfig(interfaceNames = ['eth0']) {
     const ethernets = {};

     interfaceNames.forEach((name) => {
       ethernets[name] = { dhcp4: true, dhcp6: false };
     });

     return {
       version: 2,
       ethernets,
     };
   }
   ```

2. **`pkg/harvester/mixins/harvester-vm/index.js`**
   ```js
   import impl, { QGA_JSON, USB_TABLET, getInterfaceNamesFromSpec, buildNetworkConfig } from './impl';
   ...
   // === 네트워크 섹션 동적 추가 ===
   const interfaceNames = getInterfaceNamesFromSpec(this.spec);
   const networkConfig = buildNetworkConfig(interfaceNames);

   userDataDoc.setIn(['network'], networkConfig);
   ```

### 7.8 WEB VNC 최적화

VNC 팝업 창(`/dashboard/.../vnc`) 하단에 라이트 테마 흰색 여백이 노출되는 현상을 차단하고 뷰포트 스케일링을 활성화합니다.

1. **`pkg/harvester/pages/c/_cluster/console/_uid/vnc.vue`**  
   전역 `html`/`body` 대신 `scoped` 스타일의 `.novnc-wrapper`에 `100vh x 100vw`와 다크 배경(`#141419`)을 적용합니다.
   ```scss
   <style lang="scss" scoped>
   .novnc-wrapper {
     height: 100vh;
     width: 100vw;
     background-color: #141419;
     display: flex;
     flex-direction: column;
     overflow: hidden;

     :deep(#app),
     :deep(.vm-console) {
       height: 100%;
       width: 100%;
       display: flex;
       flex-direction: column;
       flex: 1;
       background-color: #141419;
     }

     :deep(.combination-keys) {
       flex: 0 0 34px;
       height: 34px;
     }

     :deep(.novnc-console),
     :deep(.novnc-view) {
       flex: 1;
       height: 100%;
       width: 100%;
       display: flex;
       align-items: center;
       justify-content: center;
       background-color: #000;
     }
   }
   </style>
   ```

2. **`pkg/harvester/components/novnc/NovncConsoleWrapper.vue`**
   ```scss
   <style lang="scss" scoped>
     .vm-console {
       height: 90%;
       display: grid;
       grid-template-rows: 30px 1fr;
       background-color: #141419;
     }

     .combination-keys {
       background: rgb(40, 40, 40);
     }
   </style>
   ```

3. **`pkg/harvester/components/novnc/NovncConsole.vue`**
   - 템플릿 루트 `<div class="novnc-console">`, 캔버스 래퍼 `<div ref="view" class="novnc-view" />` 클래스 추가
   - `connect()` 메서드에 `rfb.scaleViewport = true;` 추가
   - `<style lang="scss" scoped>`에 `.novnc-console` (`height: 90%; width: 90%; background-color: #000;`) 및 `.novnc-view` 플렉스 중앙 정렬 스타일 추가

---

## 8. Infinitystack UI 빌드

### 8.1 ~ 8.2 GitHub 저장소 및 Personal Access Token(PAT) 구성

1. GitHub에 대상 저장소(예: `oshyuni93/harvester-ui-extension`, 개발 Public / 운영 Private)를 생성합니다.
2. `Settings > Developer settings > Personal access tokens > Tokens (classic)`에서 새 토큰을 발급합니다.
   - **Token 이름:** `WORKFLOW_PAT`
   - **권한(Scopes):** `repo`, `workflow`, `write:packages`, `delete:packages`
   - 발급된 토큰은 안전한 비밀 저장소에 보관합니다. (**소스코드나 문서에 평문 커밋 금지**)

### 8.3 로컬 개발환경과 GitHub 연결

```bash
cd harvester-ui-extension
rm -rf .git
git init
git remote add origin https://github.com/<YOUR_GITHUB_ID>/harvester-ui-extension.git

# PAT 인증을 사용한 remote 설정 (필요 시)
git remote set-url origin https://<YOUR_GITHUB_ID>:<YOUR_GITHUB_PAT>@github.com/<YOUR_GITHUB_ID>/harvester-ui-extension.git
git remote -v

# Git 사용자 설정 및 최초 푸시
git config --global user.email "<github-email>"
git config --global user.name "<github-username>"
git checkout -b main
git add .
git commit -m "chore: initial commit"
git push origin main
```

### 8.4 GitHub Actions Secret (`WORKFLOW_PAT`) 등록

대상 GitHub 리포지토리의 **`Settings > Secrets and variables > Actions > New repository secret`**에서 다음 Secret을 추가합니다.
- **Name:** `WORKFLOW_PAT`
- **Value:** 8.2절에서 생성한 `<YOUR_GITHUB_PAT>`

### 8.5 이미지 빌드 워크플로우 (`.github/workflows/build-image.yml`)

```yaml
name: Dispatch Harvester-ui-extension image

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

env:
  REGISTRY: ghcr.io
  IMAGE_NAME: ${{ github.repository }}

jobs:
  build:
    name: Build Harvester-ui-extension image
    runs-on: ubuntu-latest
    permissions:
      actions: write
      contents: read
      packages: write

    steps:
      - name: Checkout repository
        uses: actions/checkout@v2
        with:
          token: ${{ secrets.WORKFLOW_PAT }}
          submodules: recursive

      - name: Set up QEMU
        uses: docker/setup-qemu-action@v1

      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v1

      - name: Login to GitHub Container Registry
        uses: docker/login-action@v2
        with:
          registry: ${{ env.REGISTRY }}
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Build and push Harvester-ui-extension image
        uses: docker/build-push-action@v2
        with:
          context: .
          file: ./Dockerfile.example
          push: true
          tags: |
            ${{ env.REGISTRY }}/${{ env.IMAGE_NAME }}:v1.8.2
```

### 8.6 `Dockerfile.example` (`v1.8.2-custom` 실제 코드)

```dockerfile
FROM node:24-alpine AS builder

# git 및 필수 빌드 도구 설치
RUN apk add --no-cache git bash

WORKDIR /src

COPY . .

# build-embedded 스크립트 실행 (latest-embedded 및 latest.tar.gz 생성)
ENV NODE_OPTIONS="--max-old-space-size=8192"
RUN bash scripts/build-embedded

FROM rancher/harvester:v1.8.2
WORKDIR /var/lib/harvester

# 빌더에서 생성된 v1.8.2.tar.gz를 복사하고 압축 해제
COPY --from=builder /src/dist/latest.tar.gz /tmp/v1.8.2.tar.gz

# 기존 UI 파일을 삭제하고, 새로 빌드된 UI 파일의 압축을 해제합니다.
RUN rm -rf /usr/share/harvester/harvester/fonts \
    /usr/share/harvester/harvester/img \
    /usr/share/harvester/harvester/js \
    /usr/share/harvester/harvester/favicon.ico \
    /usr/share/harvester/harvester/favicon.png \
    /usr/share/harvester/harvester/docs \
    /usr/share/harvester/harvester/index.html \
    /usr/share/harvester/harvester/loading-indicator.html && \
    tar -xzf /tmp/v1.8.2.tar.gz -C /usr/share/harvester/harvester --strip-components=2 && \
    rm /tmp/v1.8.2.tar.gz

# 원하는 favicon을 직접 덮어쓰기
COPY custom-static/favicon.ico /usr/share/harvester/harvester/favicon.ico
COPY custom-static/favicon.png /usr/share/harvester/harvester/favicon.png
COPY custom-static/favicon.png /usr/share/harvester/harvester/img/favicon.png
COPY custom-static/docs      /usr/share/harvester/harvester/docs/

# img/favicon.png 파일 하나로 favicon.*.png 및 harvester.*.png 파일들을 모두 덮어쓰기
RUN cd /usr/share/harvester/harvester/img && \
    for f in favicon.*.png; do [ "$f" != "favicon.png" ] && cp -f favicon.png "$f"; done && \
    for f in harvester.*.png; do cp -f favicon.png "$f"; done

# ==============================================================================
# GPU 모니터링 매니페스트 및 자동 적용 스크립트 설정 (Step 2 반영)
# ==============================================================================
RUN mkdir -p /var/lib/harvester/manifests
COPY manifests/harvester-gpu-monitoring-stack.yaml /var/lib/harvester/manifests/harvester-gpu-monitoring-stack.yaml
COPY custom-static/apply-gpu-monitoring.sh /usr/local/bin/apply-gpu-monitoring.sh
RUN chmod +x /usr/local/bin/apply-gpu-monitoring.sh && \
    if [ -f /usr/bin/entrypoint.sh ]; then \
        sed -i '2i /usr/local/bin/apply-gpu-monitoring.sh' /usr/bin/entrypoint.sh; \
    fi

ENV RANCHER_ENV="harvester"
```

### 8.7 ~ 8.9 소스코드 커밋, GitHub Actions 및 GHCR 패키지 확인

```bash
git add .
git commit -m "feat: update infinitystack v1.8.2 customization"
git push origin main
```

- Push 즉시 GitHub Actions의 `Dispatch Harvester-ui-extension image` 워크플로우가 실행됩니다 (약 8~10분 소요).
- 성공 시 `ghcr.io/<YOUR_GITHUB_ID>/harvester-ui-extension:v1.8.2` 패키지가 등록됩니다.

### 8.10 사내 Private Registry(Harbor 등) 태깅 및 푸시 (Optional)

```bash
echo <YOUR_GITHUB_PAT> | docker login ghcr.io -u <YOUR_GITHUB_ID> --password-stdin
docker pull ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2
docker tag ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2 <Private_Registry>/<Repo>:<Tag>
docker push <Private_Registry>/<Repo>:<Tag>
```

### 8.11 로컬 환경 개발 모드 실행

```bash
cd ~/harvester-ui-extension
yarn install --ignore-engines
RANCHER_ENV=harvester API=https://192.168.100.10 yarn dev
```

### 8.12 내부 임베드(Embedded) 빌드

Harvester 어플라이언스(`/usr/share/harvester/harvester`)나 Docker 이미지에 UI를 직접 내장할 때 사용합니다. `RESOURCE_BASE`가 `/dashboard/`로 고정되며 `dist/<version>-embedded` 및 `dist/<version>.tar.gz`가 생성됩니다.

```bash
cd ~/harvester-ui-extension
./scripts/build-embedded
```

> `v1.8.2-custom`에서는 `scripts/build-embedded` 원본을 유지하여 `dist/latest.tar.gz`를 생성하고, `Dockerfile.example`에서 이를 `/tmp/v1.8.2.tar.gz`로 복사해 압축 해제합니다.

---

## 9. `harvester-ui-extension` Chart 만들기

Harvester UI를 Rancher UI Extension으로 통합 배포하기 위한 Helm Chart 저장소(`gh-pages`) 구성 절차입니다.

### 9.1 `gh-pages` 브랜치 생성

```bash
git clone -b gh-pages https://github.com/harvester/harvester-ui-extension.git
rm -rf .git
git init
git remote add origin https://<YOUR_GITHUB_ID>:<YOUR_GITHUB_PAT>@github.com/<YOUR_GITHUB_ID>/harvester-ui-extension.git
git checkout -b gh-pages
git add .
git commit -m "chore: init gh-pages"
git push origin gh-pages --force
```

### 9.2 GitHub Tag 생성 및 재생성

```bash
# 태그 생성 및 푸시
git tag v1.8.2
git push origin v1.8.2

# 기존 태그를 삭제하고 main 기준으로 재생성할 경우
git tag -d v1.8.2
git push origin :refs/tags/v1.8.2
git checkout main
git pull origin main
git tag v1.8.2 main
git push origin v1.8.2
```

### 9.3 ~ 9.5 GitHub Release 생성 및 확인

1. GitHub 웹 UI에서 **Releases > Create a new release**를 클릭합니다.
2. 태그(`v1.8.2`)와 대상 브랜치(`main`)를 선택하고 **Generate release notes** → **Publish release**를 클릭합니다.
3. GitHub Actions의 `Build and Release Extension Charts on Release` 워크플로우가 완료되면 `gh-pages` 브랜치의 `charts/`, `assets/`, `index.yaml`이 자동 갱신됩니다.

---

## 10. Infinitystack ISO 빌드 및 배포

### 10.1 ~ 10.2 UI 및 커스텀 Docker 이미지 빌드 확인

```bash
yarn install
yarn build
ls -al dist
```
GitHub Actions에서 `Dispatch Harvester-ui-extension image` 성공 및 `ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2` 생성을 확인합니다.

### 10.3 Harvester Installer ISO 통합

폐쇄망(Air-Gap) 또는 초기 설치용 ISO를 구성합니다.

```bash
git clone -b v1.8.2 https://github.com/harvester/harvester-installer.git
cd harvester-installer
make
ls dist/artifacts/*.iso
```

생성된 `dist/artifacts/harvester-master-amd64.iso` 내부의 `harvester` 컨테이너 이미지를 커스텀 이미지로 교체하기 위해 `scripts/mode_iso.sh`를 실행합니다.

> **주의:** 아래 `mode_iso.sh` 스크립트는 DOCX 원문(v1.5/v1.7.1 기준)을 정리한 템플릿입니다. `v1.8.2` ISO 적용 시 상단 이미지 태그 변수(`ORIG_IMAGE`, `CUSTOM_IMAGE`)를 대상 Harvester Installer의 실제 이미지 태그(예: `docker.io/rancher/harvester:v1.8.2` 및 `ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2`)에 맞게 수정해 사용하세요.

<details>
<summary><code>scripts/mode_iso.sh</code> 전체 스크립트 보기</summary>

```bash
#!/bin/bash
set -e

# 작업 디렉토리 및 이미지 설정 (버전에 맞게 수정)
TEMP_ISO_DIR="temp_iso"
IMAGE_WORK_DIR="image_work"
ISO_FILE="dist/artifacts/harvester-master-amd64.iso"
MODIFIED_ISO="dist/artifacts/harvester-master-amd64-modified.iso"
SHA512_FILE="dist/artifacts/harvester-master-amd64.sha512"

ORIG_IMAGE="docker.io/rancher/harvester:v1.8.2"          # 원문: docker.io/rancher/harvester:v1.5-head
ORIG_SHORT="rancher/harvester:v1.8.2"                    # 원문: rancher/harvester:v1.5-head
CUSTOM_IMAGE="ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2"
ARCHIVE_NAME="harvester-images-master.tar.zst"

echo "Installing required packages..."
sudo apt-get install -y p7zip-full xorriso zstd jq

# 1. 대체할 이미지 준비
echo "Preparing replacement image..."
docker rmi "$ORIG_IMAGE" || true
docker rmi "$CUSTOM_IMAGE" || true
docker pull "$CUSTOM_IMAGE"
docker tag "$CUSTOM_IMAGE" "$ORIG_IMAGE"
docker save "$ORIG_IMAGE" > new_image.tar

# 2. ISO 파일 추출
echo "Extracting ISO file..."
rm -rf "$TEMP_ISO_DIR"
mkdir -p "$TEMP_ISO_DIR"
cd "$TEMP_ISO_DIR"
7z x -y "../$ISO_FILE"
cd ..

# 3. 이미지 아카이브 추출 및 교체
echo "Replacing image..."
rm -rf "$IMAGE_WORK_DIR"
mkdir -p "$IMAGE_WORK_DIR"
cd "$IMAGE_WORK_DIR"
cp "../$TEMP_ISO_DIR/bundle/harvester/images/$ARCHIVE_NAME" ./
tar -xf "$ARCHIVE_NAME"

mkdir -p new_image
cd new_image
tar xf ../../new_image.tar
cd ..

# 기존 harvester 이미지의 blob 삭제
if [ -f "manifest.json" ]; then
  OLD_HARVESTER_LAYERS=$(jq -r ".[] | select(.RepoTags[]? | contains(\"$ORIG_SHORT\")) | .Layers[]" manifest.json 2>/dev/null || echo "")
  OLD_HARVESTER_CONFIG=$(jq -r ".[] | select(.RepoTags[]? | contains(\"$ORIG_SHORT\")) | .Config" manifest.json 2>/dev/null || echo "")
fi

if [ -f "index.json" ]; then
  OLD_HARVESTER_DIGESTS=$(jq -r ".manifests[] | select(.annotations.\"io.containerd.image.name\" == \"$ORIG_IMAGE\") | .digest" index.json 2>/dev/null || echo "")
fi

for layer in ${OLD_HARVESTER_LAYERS[@]}; do
  layer_file="${layer#blobs/sha256/}"
  [ -n "$layer_file" ] && [ -f "blobs/sha256/$layer_file" ] && rm -f "blobs/sha256/$layer_file"
done

for digest in ${OLD_HARVESTER_DIGESTS[@]}; do
  if [ -n "$digest" ]; then
    digest_sha256=$(echo "$digest" | sed 's/sha256://')
    [ -f "blobs/sha256/$digest_sha256" ] && rm -f "blobs/sha256/$digest_sha256"
  fi
done

if [ -n "$OLD_HARVESTER_CONFIG" ]; then
  config_file="${OLD_HARVESTER_CONFIG#blobs/sha256/}"
  [ -f "blobs/sha256/$config_file" ] && rm -f "blobs/sha256/$config_file"
fi

# 새 이미지 blob 복사 및 메타데이터(index.json, manifest.json) 갱신
[ -d "new_image/blobs" ] && cp -r new_image/blobs/* blobs/
NEW_INDEX=$(cat new_image/index.json)
NEW_MANIFEST=$(cat new_image/manifest.json)

cp index.json index.json.backup
cp manifest.json manifest.json.backup

if [ -f "index.json" ]; then
  jq "del(.manifests[] | select(.annotations.\"io.containerd.image.name\" == \"$ORIG_IMAGE\"))" index.json > index.json.tmp
  NEW_HARVESTER_ENTRY=$(echo "$NEW_INDEX" | jq -c ".manifests[] | select(.annotations.\"io.containerd.image.name\" == \"$ORIG_IMAGE\")")
  if [ -n "$NEW_HARVESTER_ENTRY" ] && [ "$NEW_HARVESTER_ENTRY" != "null" ]; then
    jq --argjson new_entry "$NEW_HARVESTER_ENTRY" '.manifests += [$new_entry]' index.json.tmp > index.json
  else
    mv index.json.tmp index.json
  fi
fi

if [ -f "manifest.json" ]; then
  jq "del(.[] | select(.RepoTags[]? | contains(\"$ORIG_SHORT\")))" manifest.json > manifest.json.tmp
  NEW_HARVESTER_MANIFEST=$(echo "$NEW_MANIFEST" | jq -c ".[] | select(.RepoTags[]? | contains(\"$ORIG_IMAGE\"))")
  if [ -z "$NEW_HARVESTER_MANIFEST" ] || [ "$NEW_HARVESTER_MANIFEST" = "null" ]; then
    NEW_HARVESTER_MANIFEST=$(echo "$NEW_MANIFEST" | jq -c ".[] | select(.RepoTags[]? | contains(\"$ORIG_SHORT\"))")
  fi
  if [ -z "$NEW_HARVESTER_MANIFEST" ] || [ "$NEW_HARVESTER_MANIFEST" = "null" ]; then
    NEW_HARVESTER_MANIFEST=$(echo "$NEW_MANIFEST" | jq -c ".[] | select(.RepoTags[]? | contains(\"$CUSTOM_IMAGE\"))")
  fi
  if [ -n "$NEW_HARVESTER_MANIFEST" ] && [ "$NEW_HARVESTER_MANIFEST" != "null" ]; then
    MODIFIED_MANIFEST=$(echo "$NEW_HARVESTER_MANIFEST" | jq ".RepoTags = [\"$ORIG_SHORT\"]")
    jq --argjson new_manifest "$MODIFIED_MANIFEST" '. += [$new_manifest]' manifest.json.tmp > manifest.json
  else
    mv manifest.json.tmp manifest.json
  fi
fi

# 아카이브 재압축 및 ISO 반영
rm -f "$ARCHIVE_NAME"
tar -cf - blobs index.json manifest.json oci-layout repositories | zstd -f -o "$ARCHIVE_NAME"
cp "$ARCHIVE_NAME" "../$TEMP_ISO_DIR/bundle/harvester/images/"
cd ..

# 4. ISO 재생성
rm -f "$MODIFIED_ISO"
xorriso -volid "COS_LIVE" \
  -joliet on -padding 0 \
  -outdev "$MODIFIED_ISO" \
  -map "$TEMP_ISO_DIR" / -chmod 0755 -- \
  -boot_image grub bin_path="boot/x86_64/loader/eltorito.img" \
  -boot_image grub grub2_mbr="$TEMP_ISO_DIR/boot/x86_64/loader/boot_hybrid.img" \
  -boot_image grub grub2_boot_info=on \
  -boot_image any partition_offset=16 \
  -boot_image any cat_path="boot/x86_64/boot.catalog" \
  -boot_image any cat_hidden=on \
  -boot_image any boot_info_table=on \
  -boot_image any platform_id=0x00 \
  -boot_image any emul_type=no_emulation \
  -boot_image any load_size=2048 \
  -append_partition 2 0xef "$TEMP_ISO_DIR/boot/uefi.img" \
  -boot_image any next \
  -boot_image any efi_path=--interval:appended_partition_2:all:: \
  -boot_image any platform_id=0xef \
  -boot_image any emul_type=no_emulation

rm -f "$ISO_FILE"
mv "$MODIFIED_ISO" "$ISO_FILE"

# SHA512 해시 갱신
{
  sha512sum "dist/artifacts/harvester-master-amd64-net-install.iso" | awk '{print $1 "  " gensub(".*/", "", 1, $2)}'
  sha512sum "dist/artifacts/harvester-master-amd64.iso" | awk '{print $1 "  " gensub(".*/", "", 1, $2)}'
  sha512sum "dist/artifacts/harvester-master-initrd-amd64" | awk '{print $1 "  " gensub(".*/", "", 1, $2)}'
  sha512sum "dist/artifacts/harvester-master-rootfs-amd64.squashfs" | awk '{print $1 "  " gensub(".*/", "", 1, $2)}'
  sha512sum "dist/artifacts/harvester-master-vmlinuz-amd64" | awk '{print $1 "  " gensub(".*/", "", 1, $2)}'
} > "$SHA512_FILE"

rm -rf "$TEMP_ISO_DIR" "$IMAGE_WORK_DIR" new_image.tar "$ARCHIVE_NAME"
echo "완료: $ISO_FILE / $SHA512_FILE"
```

</details>

### 10.4 ~ 10.6 부팅 미디어 구성 및 설치 후 접근

1. `Rufus` 등을 사용하여 `dist/artifacts/harvester-master-amd64.iso`로 부팅 USB를 생성하거나 서버 IPMI/BMC 가상 미디어로 마운트합니다.
2. 설치 완료 후 `https://<infinitystack-dashboard-ip>:<port>/`로 접속하여 Infinitystack 로그인 화면 및 한국어 기본 적용을 확인합니다.

---

## 11. Helm Upgrade 및 `kubectl patch` 방식 패치

이미 설치된 Infinitystack(Harvester) 클러스터의 UI 이미지를 패치할 때 사용합니다.

### 11.1 `kubectl`, `helm` 설치

```bash
sudo snap install kubectl --classic
sudo snap install helm --classic
```

### 11.2 KubeConfig 획득 및 설정

1. Infinitystack 웹 UI 좌측 하단 **지원(Support)** 페이지에서 **KubeConfig 다운로드**(`infinitystack.yaml`)를 수행합니다.
   ```yaml
   apiVersion: v1
   kind: Config
   clusters:
   - name: "infinitystack"
     cluster:
       server: "https://<harvester-ip>:8443/k8s/clusters/<cluster-id>"
       certificate-authority-data: "<BASE64_CA_DATA>"
   users:
   - name: "infinitystack"
     user:
       token: "<KUBECONFIG_TOKEN>"
   contexts:
   - name: "infinitystack"
     context:
       user: "infinitystack"
       cluster: "infinitystack"
   current-context: "infinitystack"
   ```
2. 로컬 계정에 설정 및 연결 확인:
   ```bash
   mkdir -p ~/.kube
   cp infinitystack.yaml ~/.kube/config
   sudo chown $USER:$USER ~/.kube/config
   kubectl get pod -A
   ```

### 11.3 Helm Upgrade 방식 패치 (비권장)

```bash
helm list -n harvester-system

# 로컬 Chart 사용 시
git clone -b v1.8.2 https://github.com/harvester/harvester.git
helm upgrade harvester ./harvester/deploy/charts/harvester \
  -n harvester-system \
  --reuse-values \
  --set harvester.image.repository=ghcr.io/oshyuni93/harvester-ui-extension \
  --set harvester.image.tag=v1.8.2
```

### 11.4 `kubectl patch`로 Deployment 직접 수정 (권장)

`harvester` Deployment가 커스텀 이미지로 롤링 업데이트됩니다. (Helm 메타데이터에는 미반영되므로 Helm 재설치 시 덮어씌워질 수 있음)

```bash
kubectl patch deployment harvester -n harvester-system \
  -p '{"spec":{"template":{"spec":{"containers":[{"name":"apiserver","image":"ghcr.io/oshyuni93/harvester-ui-extension:v1.8.2"}]}}}}'
```

---

## 12. Trouble-Shooting & Bug-Fix (참고)

### 12.1 가상머신 생성 시 IPv6 문제
- [7.7 DHCP IPv6 비활성화](#77-dhcp-ipv6-비활성화-vm-cloud-init-네트워크-동적-주입) 참조.

### 12.2 자동 업그레이드 비활성화
- 대시보드 버튼 숨김: [7.5 Upgrade 메뉴 삭제](#75-upgrade-메뉴-삭제) (`pkg/harvester/components/HarvesterUpgrade.vue`).
- *(참고 — `v1.8.2-custom` 미적용)* 설정 편집 화면에서도 `upgrade-checker-enabled`를 강제로 `false` 처리하려면 `pkg/harvester/edit/harvesterhci.io.setting.vue`에 아래 로직을 추가할 수 있습니다.
  ```js
  if (this.value.id === 'upgrade-checker-enabled') {
    this.value.value = 'false'; // 강제로 false로 덮어쓰기
  }
  ```

### 12.3 MKDocs 로컬 환경 구축 및 테스트

```bash
cd mkdocs/user
sudo apt update && sudo apt install python3-venv -y
python3 -m venv venv
source venv/bin/activate
pip install mkdocs-material pymdown-extensions

# 로컬 미리보기 서버 (http://localhost:8000)
mkdocs serve

# 정적 사이트 빌드 및 복사
mkdocs build
cd ../..
mkdir -p custom-static/docs
cp -r mkdocs/user/site/* custom-static/docs/
```

---

## 13. GPU 성능 측정항목 표현

Infinitystack(Harvester)에서 VM에 GPU가 **PCI Passthrough**로 할당된 경우, 물리 GPU 제어권이 VFIO 드라이버를 통해 게스트 OS로 완전히 넘어가므로 호스트에서는 GPU 코어 사용률/VRAM 사용량을 직접 읽을 수 없습니다. 따라서 VM 내부에서 `dcgm-exporter`(포트 `9400`)를 실행하고, Harvester 클러스터의 Prometheus가 이를 스크랩하여 Grafana 및 Infinitystack UI에 노출하는 구조로 구현합니다.

```mermaid
flowchart TB
    subgraph VM["가상머신 (예: gpu-server)"]
        GPU["Physical GPU (PCI Passthrough / vGPU)"]
        DCGM["dcgm-exporter (:9400)"]
        GPU --> DCGM
    end

    subgraph Cluster["Harvester 클러스터 (Infinitystack)"]
        Daemon["apply-gpu-monitoring.sh\n(30초 주기 동적 IP 탐색 → Endpoints 동기화)"]
        SM["Service / Endpoints / ServiceMonitor\n(cattle-monitoring-system: vm-gpu-server-dcgm)"]
        Prom["Prometheus (cattle-monitoring-system)"]
        Grafana["Grafana (cattle-dashboards ConfigMap 2종)"]
        UI["Infinitystack UI (harvester-ui-extension)\n• 대시보드: GPU 게이지 & GPU 측정항목 탭\n• VM 상세: 가상 머신 GPU 측정항목 탭"]

        Daemon --> SM
        SM --> Prom
        Prom --> Grafana
        Grafana --> UI
    end

    DCGM -- "메트릭 스크랩 (:9400)" --> Prom
```

### 13.1 가상머신 상세 화면 GPU 탭 추가

**대상 파일:** `pkg/harvester/detail/kubevirt.io.virtualmachine/index.vue`

- Grafana 대시보드 프록시 URL 추가:
  ```js
  const VM_GPU_METRICS_DETAIL_URL = '/api/v1/namespaces/cattle-monitoring-system/services/http:rancher-monitoring-grafana:80/proxy/d/harvester-vm-gpu-detail-1/vm-gpu-info-detail?orgId=1';
  ```
- `fetch()` 내 `allDashboardsExist(...)`로 `showVmGpuMetrics` 상태 확인.
- GPU 할당 감지(`hasGpuDevices`): `hostDevices` 이름에 `nvidia`/`gpu`/`ga100`이 포함되거나 `provisionedVGpus`가 존재하는 경우에만 `true`.
- 조건부 탭 렌더링 (`weight="2.45"`, 기존 `[가상 머신 측정항목]` 옆에 노출):
  ```html
  <Tab
    v-if="showGpuTab"
    name="vm-gpu-metrics"
    :label="t('harvester.virtualMachine.detail.tabs.gpuMetrics', null, '가상 머신 GPU 측정항목')"
    :weight="2.45"
  >
    <template #default="props">
      <DashboardMetrics
        v-if="props.active"
        :detail-url="VM_GPU_METRICS_DETAIL_URL"
        graph-height="550px"
        :has-summary-and-detail="false"
        :vars="graphVars"
      />
    </template>
  </Tab>
  ```

### 13.2 Infinitystack 메인 대시보드 GPU 게이지 & 탭 연동

**대상 파일:** `pkg/harvester/list/harvesterhci.io.dashboard.vue`

- Grafana 대시보드 프록시 URL 추가:
  ```js
  const GPU_DASHBOARD_METRICS_URL = '/api/v1/namespaces/cattle-monitoring-system/services/http:rancher-monitoring-grafana:80/proxy/d/Oxed_c6Wz/nvidia-dcgm-exporter-dashboard?orgId=1';
  ```
- `fetch()`에서 `HCI.PCI_DEVICE` 리소스 조회 및 `showGpuMetrics` 확인.
- computed 속성 추가: `gpuPciDevices` (설명/이름 또는 PCI Vendor ID `10de` 기준 NVIDIA GPU 필터링), `hasGpuDevices`, `gpuTotal`, `gpuAllocated`, `gpuGauge`, `hasMetricsTabs` 확장.
- 상단 용량 게이지 및 하단 메트릭 탭 추가:
  ```html
  <HardwareResourceGauge
    v-if="hasGpuDevices"
    name="GPU"
    :reserved="gpuGauge"
    :reserved-title="t('harvester.dashboard.hardwareResourceGauge.allocated')"
  />
  ```
  ```html
  <Tab
    v-if="hasGpuDevices && (showGpuMetrics || showVmMetrics)"
    name="gpu-metric"
    :label="t('harvester.dashboard.sections.gpuMetrics.label', null, 'GPU 측정항목')"
    :weight="97"
  >
    <template #default="props">
      <DashboardMetrics
        v-if="props.active"
        :detail-url="GPU_DASHBOARD_METRICS_URL"
        graph-height="825px"
        :has-summary-and-detail="false"
      />
    </template>
  </Tab>
  ```

**i18n 키 추가:**
- `pkg/harvester/l10n/ko-kr.yaml`:
  ```yaml
  harvester:
    dashboard:
      sections:
        gpuMetrics:
          label: GPU 측정항목
    virtualMachine:
      detail:
        tabs:
          gpuMetrics: 가상 머신 GPU 측정항목
  ```
- `pkg/harvester/l10n/en-us.yaml`:
  ```yaml
  harvester:
    dashboard:
      sections:
        gpuMetrics:
          label: GPU Metrics
    virtualMachine:
      detail:
        tabs:
          gpuMetrics: Virtual Machine GPU Metrics
  ```

### 13.3 Grafana 대시보드 및 Prometheus 수집 매니페스트 (`manifests/`)

| 파일 | 역할 및 포함 리소스 |
|---|---|
| `manifests/harvester-gpu-monitoring-stack.yaml` | 통합 배포 매니페스트:<br>• `Service`, `Endpoints`, `ServiceMonitor` (`cattle-monitoring-system/vm-gpu-server-dcgm`)<br>• `ConfigMap` `cattle-dashboards/harvester-vm-gpu-dashboard` (UID: `harvester-vm-gpu-detail-1`)<br>• `ConfigMap` `cattle-dashboards/harvester-cluster-gpu-dashboard` (UID: `Oxed_c6Wz`) |
| `manifests/harvester-vm-gpu-detail.json` | 가상머신 상세 GPU Grafana 대시보드 원본 JSON |
| `manifests/nvidia-dcgm-custom.json` | 클러스터 전체 NVIDIA DCGM Grafana 대시보드 원본 JSON |

### 13.4 자동 적용 및 동적 GPU IP 동기화 데몬 (`custom-static/apply-gpu-monitoring.sh`)

컨테이너 기동 시 백그라운드에서 실행되어:
1. Kubernetes API 준비 대기 (최대 5분)
2. 이전 `default` 네임스페이스의 레거시 `vm-gpu-server-dcgm` 리소스 정리
3. `/var/lib/harvester/manifests/harvester-gpu-monitoring-stack.yaml` 적용 및 `rancher-monitoring-grafana` Deployment 롤링 재시작
4. **동적 GPU 호스트 자동 탐색 및 30초 주기 Endpoints 동기화**:
   - KubeVirt VMI (`hostDevices` 보유 VM IP)
   - Kubernetes GPU 노드 (`nvidia.com/gpu` 할당 노드 IP)
   - 클러스터 내 `dcgm-exporter` Pod IP
   - 변경 감지 시 `cattle-monitoring-system/vm-gpu-server-dcgm` Endpoints (`port: 9400`) 자동 갱신

<details>
<summary><code>custom-static/apply-gpu-monitoring.sh</code> 실제 코드 보기</summary>

```bash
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

  echo "[Infinitystack-GPU] Performing initial GPU IP discovery..."
  sync_endpoints

  echo "[Infinitystack-GPU] Starting periodic GPU IP discovery loop (interval: 30s)..."
  while true; do
    sleep 30
    sync_endpoints
  done
) &
```

</details>

### 13.5 `Dockerfile.example` 반영

`Dockerfile.example` 하단에 매니페스트 및 스크립트를 복사하고, 컨테이너 진입점(`/usr/bin/entrypoint.sh`) 2번째 줄에 자동 실행을 등록합니다.

```dockerfile
RUN mkdir -p /var/lib/harvester/manifests
COPY manifests/harvester-gpu-monitoring-stack.yaml /var/lib/harvester/manifests/harvester-gpu-monitoring-stack.yaml
COPY custom-static/apply-gpu-monitoring.sh /usr/local/bin/apply-gpu-monitoring.sh
RUN chmod +x /usr/local/bin/apply-gpu-monitoring.sh && \
    if [ -f /usr/bin/entrypoint.sh ]; then \
        sed -i '2i /usr/local/bin/apply-gpu-monitoring.sh' /usr/bin/entrypoint.sh; \
    fi
```
