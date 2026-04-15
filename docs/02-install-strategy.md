# 02. 설치 전략

> 상태: 설계 확정 | 2026-04-08

---

## 설치 Stage 모델

사용자 환경에 따라 3가지 Stage가 존재한다.

```
Stage 0: Windows Only (WSL 없음)
Stage 1: WSL (WSL만 또는 WSL 추가 설치 후)
Stage 2: macOS
```

---

## Stage 0: Windows Only

WSL이 없는 Windows 환경. 도구를 Windows Python에 직접 설치한다.

```
설치:         powershell setup.ps1
Python:       Windows Python 3.10+
도구 위치:    C:\Users\{user}\sbx-work\ 또는 D:\sbx-work\
.env:         같은 디렉토리
Hook 셸:      Git Bash (Windows Git에 포함)
대시보드:     python scripts\dashboard\server.py

프로젝트 hooks:
  Claude Code (Windows) > Git Bash hooks > Windows Python 도구
  → 정상 동작. 제약 없음.
```

### 나중에 WSL 추가 설치하는 경우

```bash
# WSL 설치 후, WSL 터미널에서:
bash setup.sh --migrate-from-windows

# 자동 수행:
# 1. /mnt/c/Users/{user}/sbx-work/workspace.yaml 감지
# 2. ~/sbx-work/ 에 workspace 생성
# 3. 각 tool 레포를 WSL로 fresh git clone
# 4. pip install -e (WSL Python)
# 5. .env 복사
# 6. Windows 드라이브 프로젝트 hook_mode를 wsl-bridge로 업데이트
# 7. Windows 측 도구 제거 여부 안내 (선택)
```

workspace.yaml에 마이그레이션 이력을 기록한다:

```yaml
meta:
  stage: wsl
  migrated_from_windows: 2026-04-08
```

---

## Stage 1: WSL

모든 도구를 WSL에 설치. 가장 권장되는 환경.

```
설치:         bash setup.sh
Python:       WSL Python 3.12+
도구 위치:    ~/sbx-work/
.env:         ~/sbx-work/.env
Hook 셸:      bash (native)
대시보드:     bash dashboard.sh
```

### 프로젝트 위치에 따른 실행 전략

```
Case 1: WSL 파일시스템의 프로젝트 (sandbox, 소규모 Python)
────────────────────────────────────────────────────────

  위치: ~/sbx-work/sandbox/
  Claude Code 실행: WSL 터미널에서
  파일 I/O: 네이티브 ext4 → 빠름
  hooks: bash 직접 호출 → 빠름
  hook_mode: native

Case 2: Windows 드라이브의 대형 프로젝트 (client, Unreal)
────────────────────────────────────────────────────────

  위치: D:\repos\client
  Claude Code 실행: Windows 측 (VS Code, Desktop App)
  파일 I/O: 네이티브 NTFS → 빠름
  hooks: wsl prefix로 WSL 도구 호출
  hook_mode: wsl-bridge

  ※ Claude Code를 WSL에서 /mnt/d/repos/client로 실행하면 안 됨
    → 9p 브릿지로 대형 프로젝트는 수 분 단위로 느려짐
    → setup-project.py가 이 경우 경고를 출력함

Case 3: /mnt/ 경로에서 Claude Code를 WSL로 실행해야만 하는 경우
──────────────────────────────────────────────────────────────

  소규모 레포 (파일 수천 개 이하)라면 /mnt/d/에서도 허용 가능.
  hook_mode: native (WSL 안에서 실행하므로 wsl prefix 불필요)
  setup-project.py가 파일 수 기반으로 경고 수준 결정.
```

### 성능 참고치

```
                ext4 (WSL 네이티브)    NTFS via 9p (/mnt/d/)
git status      ~0.3초                 ~8-15초
파일 탐색       즉시                    2-5초/1000파일
Unreal 프로젝트 —                      수 분 (수십만 파일)
```

---

## Stage 2: macOS

WSL과 동일한 setup.sh 사용. Windows 드라이브 관련 로직은 자동 스킵.

```
설치:         bash setup.sh
Python:       brew install python@3.12 또는 시스템 Python
도구 위치:    ~/sbx-work/
Hook 셸:      bash 또는 zsh
대시보드:     bash dashboard.sh

프로젝트 hooks:
  Claude Code (macOS) > bash hooks > Python 도구
  모든 프로젝트가 네이티브 파일시스템 → 성능 이슈 없음
  hook_mode: 항상 native
```

---

## 플랫폼 감지 로직

```python
import sys, platform

def current_platform() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "linux":
        try:
            with open("/proc/version") as f:
                if "microsoft" in f.read().lower():
                    return "wsl"
        except FileNotFoundError:
            pass
        return "linux"
    if sys.platform == "win32":
        return "windows"
    return "unknown"
```

---

## 도구 레지스트리

### core (필수)

```yaml
jira-tools:
  category: core
  type: python-cli
  python: ">=3.10"
  entry_point: jira-tools
  repo: https://github.com/prauser/jira-tools.git
  requires_env:
    - ATLASSIAN_URL          # https://overdare.atlassian.net
    - ATLASSIAN_USER         # 이메일
    - ATLASSIAN_TOKEN        # API 토큰
  env_guide: "https://id.atlassian.com/manage-profile/security/api-tokens"
  post_install_test: "jira-tools search 'project=OVDR' --max 1"

slack-tools:
  category: core
  type: python-cli
  python: ">=3.10"
  entry_point: slack-tools
  requires_env:
    - SLACK_BOT_TOKEN        # xoxb-*
    - SLACK_USER_TOKEN       # xoxp-*
  optional_env:
    - SLACK_APP_TOKEN        # Socket Mode용
  env_guide: "Slack App 관리자에게 토큰 요청"
  post_install_test: "slack-tools channels --limit 1"

agentlens:
  category: core
  type: python-lib
  python: ">=3.12"
  entry_point: alens
  requires_env: []
  post_install_test: "alens sessions --limit 1"
  note: >
    로컬에서는 alens CLI로 내 세션 디버깅, 토큰/비용 확인.
    context-central에서는 자체 에이전트 세션 파싱에 사용.
    같은 파서, 다른 대상, 서로의 raw 세션은 공유하지 않음.
```

### optional (선택)

```yaml
s3-tools:
  category: optional
  type: python-cli
  python: ">=3.10"
  entry_point: s3
  requires_env:
    - MINIO_ACCESS_KEY
    - MINIO_SECRET_KEY
  optional_env:
    - AWS_REGION             # default: ap-northeast-2
  env_guide: "MinIO 관리자에게 자격증명 요청"
  post_install_test: "s3 ls"
  prerequisite: "pyproject.toml 추가 필요 (현재 독립 스크립트)"
```

---

## Hooks 관리 전략

Hook 스크립트를 각 프로젝트에 복사하지 않고 ovdr-workplace에서 중앙 관리한다.

```
ovdr-workplace/scripts/hooks/     <- 원본
  ├── log-agent-usage.sh
  ├── log-file-change.sh
  ├── pre-commit-format.sh
  └── sync-logs.sh

프로젝트별 .claude/settings.json에서 참조:

  WSL native:    "bash ~/sbx-work/ovdr-workplace/scripts/hooks/log-agent-usage.sh"
  wsl-bridge:    "wsl bash ~/sbx-work/ovdr-workplace/scripts/hooks/log-agent-usage.sh"
  Windows only:  "bash C:/Users/{user}/sbx-work/ovdr-workplace/scripts/hooks/log-agent-usage.sh"
```

장점:
- hook 중복 없음
- 업데이트하면 모든 프로젝트에 즉시 반영
- WSL 파일시스템에 있으므로 실행 빠름
- Windows 측에서 wsl bash로 호출해도 스크립트 자체는 ext4에서 실행

---

## 환경변수 관리

통합 .env 파일을 ovdr-workplace/ 루트에 둔다.

```
ovdr-workplace/.env              <- 모든 도구의 환경변수 통합
ovdr-workplace/.env.example      <- 템플릿

# 각 도구 레포의 .env는 건드리지 않음 (이미 존재하는 것은 유지)
# setup.sh가 .env를 로드하여 시스템 환경변수로 export
# 또는 각 도구가 자체 .env를 가진 경우 dotenv로 자동 로드
```

.env 충돌 방지:
- 도구별 .env가 이미 있으면 그것을 우선 사용
- ovdr-workplace/.env는 fallback 또는 도구별 .env가 없을 때 사용
- check-env.py가 양쪽을 비교하여 불일치 경고

---

## 관련 문서

- [01-architecture.md](01-architecture.md) — 전체 아키텍처
- [03-implementation.md](03-implementation.md) — 구현 로드맵
