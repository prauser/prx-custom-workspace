# 03. 구현 로드맵

> 상태: 구현 대기 | 2026-04-08

---

## 개요

7개 Step으로 나눈다. 각 Step은 독립적으로 검증 가능한 단위.
Step 1-3이 MVP (혼자 쓸 수 있는 수준), Step 4-7이 완성 (팀 배포 가능 수준).

---

## Step 1 — workspace.yaml + config 모듈

### 목표
설정 파일 스키마 확정 + 읽기/쓰기/검증 모듈.

### 산출물

| 파일 | 설명 |
|------|------|
| `workspace.yaml` | 실제 설정 (현재 환경 기준 초기값) |
| `workspace.example.yaml` | 배포용 템플릿 |
| `scripts/workspace_config.py` | YAML 로드, 저장, 검증, 플랫폼 감지 |
| `.env.example` | 통합 환경변수 템플릿 |
| `pyproject.toml` | 프로젝트 메타 (scripts 의존성: pyyaml, click) |

### 상세

workspace_config.py 함수 목록:
- `load_config(path) -> dict` — YAML 로드 + `~` 확장 + `${ENV}` 치환
- `save_config(path, config)` — YAML 저장
- `validate_config(config) -> list[str]` — 필수 필드 검증, 경로 존재 확인
- `current_platform() -> str` — macos / wsl / windows / linux
- `detect_project_mode(path) -> dict` — 경로 분석 → hook_mode 결정
- `list_tools(config, category=None) -> list` — 도구 목록
- `list_projects(config) -> list` — 프로젝트 목록

### 검증 기준
- workspace.yaml을 로드하여 현재 환경의 도구/프로젝트 목록을 JSON으로 출력
- 존재하지 않는 경로가 있으면 경고 포함

### 선행: 없음

---

## Step 2 — install_tools.py (도구 설치/제거/업데이트)

### 목표
core/optional 도구의 설치, 제거, 업데이트, 상태 확인.

### 산출물

| 파일 | 설명 |
|------|------|
| `scripts/install_tools.py` | 핵심 로직 + CLI 진입점 |

### 함수 목록
- `get_status(config) -> list[dict]` — 각 도구의 설치 여부, 버전, 업데이트 가능 여부
- `install_tool(name, config) -> dict` — git clone (없으면) + pip install -e
- `remove_tool(name, config) -> dict` — pip uninstall
- `update_tool(name, config) -> dict` — git pull + pip install -e
- `install_all(config, include_optional=False)` — core 전체 (또는 +optional)
- `check_updates(config) -> list[dict]` — 각 tool 레포 git fetch --dry-run

### 설치 순서 로직
1. 레포 존재 확인 → 없고 repo URL 있으면 git clone
2. 없고 repo URL도 없으면 skip + 경고
3. `pip install -e {path}` (또는 `uv pip install -e` if uv available)
4. entry_point 실행 가능 확인
5. post_install_test 실행 (선택)

### 검증 기준
- `python3 scripts/install_tools.py --status` → 전체 도구 상태 JSON 출력
- `python3 scripts/install_tools.py install jira-tools` → 설치 또는 "이미 설치됨"
- `python3 scripts/install_tools.py install --all` → core + optional 전체

### 선행: Step 1

---

## Step 3 — setup.sh / setup.ps1 + check_env.py

### 목표
원커맨드 설치 + 환경변수 검증. 이 Step 완료 시 `bash setup.sh`로 전체 환경 구성 가능.

### 산출물

| 파일 | 설명 |
|------|------|
| `setup.sh` | macOS/WSL 진입점 (~60줄, Python 위임) |
| `setup.ps1` | Windows 진입점 (~40줄, Python 위임) |
| `scripts/check_env.py` | 환경변수 검증 |
| `.gitignore` | .env, __pycache__, .venv 등 |

### setup.sh 흐름
1. Python 3.10+ 찾기 (python3.12 → python3 → python)
2. 없으면 설치 가이드 출력 후 종료 (brew/apt 안내)
3. `scripts/install_tools.py install --core` 호출
4. `scripts/check_env.py` 호출
5. claude-workshop deploy.sh 실행 (있으면)
6. 결과 리포트 출력

### setup.sh CLI 옵션
```
bash setup.sh                     # core 설치 + 환경검증 + config 배포
bash setup.sh --all               # core + optional 전체
bash setup.sh --only s3-tools     # 특정 도구만
bash setup.sh --update            # 모든 도구 업데이트
bash setup.sh --update jira-tools # 특정 도구 업데이트
bash setup.sh --status            # 상태만 확인
bash setup.sh --add-project NAME PATH  # 프로젝트 등록
bash setup.sh --migrate-from-windows   # Windows > WSL 마이그레이션
```

### check_env.py 함수
- `check_env(config) -> dict` — 각 도구의 필수/선택 환경변수 확인
- `find_env_file() -> Path` — .env 파일 위치 탐색
- `suggest_missing(missing_vars) -> str` — 누락 변수별 획득 가이드

### 검증 기준
- 새 WSL에서 `git clone` + `bash setup.sh` → jira-tools, slack-tools, agentlens 설치 완료
- 환경변수 누락 시 어떤 것이 필요한지 + 어디서 얻는지 안내
- `bash setup.sh --status` → 테이블 형태 상태 출력

### 선행: Step 1, Step 2

---

## Step 4 — setup_project.py (프로젝트 등록 + hooks 배포)

### 목표
크로스 드라이브 프로젝트 등록, hook_mode 자동 감지, .claude/settings.json 생성.

### 산출물

| 파일 | 설명 |
|------|------|
| `scripts/setup_project.py` | 프로젝트 등록/삭제/hooks 배포 |
| `scripts/hooks/log-agent-usage.sh` | Agent 호출 로깅 |
| `scripts/hooks/log-file-change.sh` | 파일 변경 로깅 |
| `scripts/hooks/pre-commit-format.sh` | 커밋 전 포맷 체크 |
| `scripts/hooks/sync-logs.sh` | impl-logs 동기화 |

### 함수 목록
- `add_project(name, path, tools, config) -> dict` — workspace.yaml에 등록
- `remove_project(name, config) -> dict` — workspace.yaml에서 삭제
- `setup_hooks(name, config) -> dict` — .claude/settings.json 생성
- `detect_project_mode(path) -> dict` — 경로 분석 → hook_mode + 경고
- `generate_settings_json(project, config) -> dict` — hooks 설정 생성

### hook_mode 감지 로직
```
경로가 ~/  또는 /home/  → native (WSL에서 직접 실행)
경로가 /mnt/            → native (WSL에서 접근하는 Windows 드라이브)
                          + 대형 프로젝트 경고 (파일 수 체크)
경로가 D:\ C:\          → wsl-bridge (Windows에서 실행, wsl prefix)
macOS                   → 항상 native
```

### hooks 경로 전략
```
WSL native:    "bash ~/sbx-work/ovdr-workplace/scripts/hooks/{script}.sh"
wsl-bridge:    "wsl bash ~/sbx-work/ovdr-workplace/scripts/hooks/{script}.sh"
Windows only:  "bash {workspace_path}/scripts/hooks/{script}.sh"
```

### 검증 기준
- `python3 scripts/setup_project.py add sandbox ~/sbx-work/sandbox` → workspace.yaml 업데이트
- `python3 scripts/setup_project.py setup sandbox` → .claude/settings.json 생성
- `/mnt/d/` 경로 프로젝트 등록 시 성능 경고 출력
- `D:\` 경로 프로젝트의 settings.json에 wsl prefix 포함

### 선행: Step 1, Step 3

---

## Step 5 — Dashboard API (FastAPI 서버)

### 목표
모든 스크립트 기능을 REST API로 노출. GUI의 백엔드.

### 산출물

| 파일 | 설명 |
|------|------|
| `scripts/dashboard/server.py` | FastAPI 서버 |
| `dashboard.sh` | macOS/WSL 실행 스크립트 |
| `dashboard.ps1` | Windows 실행 스크립트 |

### API 엔드포인트

```
GET  /api/status               전체 상태 (tools + projects + env)
GET  /api/tools                도구 목록 + 상태
POST /api/tools/install        도구 설치
POST /api/tools/remove         도구 제거
POST /api/tools/update         도구 업데이트
GET  /api/tools/updates        업데이트 가능 여부 확인
GET  /api/projects             프로젝트 목록
POST /api/projects             프로젝트 추가
DELETE /api/projects/{name}    프로젝트 삭제
POST /api/projects/{name}/setup  hooks 배포
GET  /api/env                  환경변수 상태
POST /api/env                  .env 수정
POST /api/deploy-config        claude-workshop 배포
GET  /api/platform             플랫폼 정보
```

### 비동기 작업 처리
설치/업데이트는 시간이 걸리므로 BackgroundTask로 처리:
```
POST /api/tools/install → 202 + task_id
GET  /api/tasks/{task_id} → 진행 상태
```

### 검증 기준
- `bash dashboard.sh` → localhost:8400 에서 서버 실행
- `curl localhost:8400/api/status` → JSON 응답
- `curl -X POST localhost:8400/api/tools/install -d '{"name":"s3-tools"}'` → 설치 시작

### 선행: Step 1, Step 2, Step 3, Step 4

---

## Step 6 — Dashboard UI (단일 HTML)

### 목표
브라우저에서 모든 관리 기능을 시각적으로 조작.

### 산출물

| 파일 | 설명 |
|------|------|
| `scripts/dashboard/index.html` | 단일 HTML (Vanilla JS, 외부 CDN 없음) |

### UI 섹션

```
┌───────────────────────────────────────────────────┐
│ OVDR Workplace                     localhost:8400  │
├───────────────────────────────────────────────────┤
│                                                    │
│ [Tools] [Projects] [Environment] [Config]          │
│                                                    │
│ Tools 탭:                                          │
│  - 각 도구 카드: 이름, 카테고리, 버전, 상태         │
│  - [Install] / [Remove] / [Update] 버튼            │
│  - 업데이트 뱃지 (commits behind 수)               │
│                                                    │
│ Projects 탭:                                       │
│  - 등록된 프로젝트 목록                              │
│  - 경로, 드라이브, hook_mode, hooks 상태            │
│  - [+ Add Project] 폼                              │
│  - [Setup Hooks] / [Remove] 버튼                   │
│                                                    │
│ Environment 탭:                                    │
│  - 환경변수 상태 (있음/없음)                         │
│  - [Edit .env] 모달                                │
│                                                    │
│ Config 탭:                                         │
│  - [Deploy Claude Config] 버튼                     │
│  - 플랫폼 정보, workspace.yaml 경로                │
│  - Stage 정보 (windows/wsl/macos)                  │
│                                                    │
└───────────────────────────────────────────────────┘
```

### 기술 선택
- 단일 HTML + inline CSS + Vanilla JS
- 외부 CDN 의존 없음 (오프라인 동작)
- fetch API로 /api/* 호출
- 설치/업데이트 중 polling으로 진행 상태 표시

### 검증 기준
- 브라우저에서 도구 설치/제거/업데이트 가능
- 프로젝트 추가/삭제/hooks 배포 가능
- 환경변수 누락 확인 + .env 편집 가능
- 실시간 설치 진행 상태 표시

### 선행: Step 5

---

## Step 7 — 부가 기능

### 목표
마이그레이션, s3-tools 패키지화, 엣지 케이스 처리.

### 산출물

| 파일 | 설명 |
|------|------|
| `scripts/migrate_windows.py` | Windows → WSL 마이그레이션 |
| s3-tools 수정 | pyproject.toml + CLI entry point 추가 |
| CLAUDE.md | Claude Code가 이 레포를 이해하기 위한 안내 |

### migrate_windows.py
- `/mnt/c/Users/*/sbx-work/workspace.yaml` 탐색
- WSL 측에 workspace 생성
- tool 레포 fresh clone + install
- .env 복사
- 프로젝트 hook_mode 업데이트

### s3-tools 패키지화
현재: 독립 Python 스크립트 (python s3ls.py ...)
변경: pyproject.toml + click CLI entry point (s3 ls, s3 find, s3 get, s3 put)
→ pip install -e 가능하도록

### 검증 기준
- s3-tools가 `pip install -e` + `s3 ls` 로 실행 가능
- Windows → WSL 마이그레이션 후 도구/프로젝트 정상 동작

### 선행: Step 3

---

## Step 간 의존성

```
Step 1 (config)
  │
  ├──> Step 2 (install_tools)
  │       │
  │       └──> Step 3 (setup.sh + check_env)  ──> Step 7 (부가)
  │               │
  │               └──> Step 4 (setup_project)
  │                       │
  │                       └──> Step 5 (API server)
  │                               │
  │                               └──> Step 6 (Dashboard UI)
```

---

## MVP 라인 vs 완성 라인

```
Step 1-3 = MVP
  → bash setup.sh로 전체 환경 구성
  → CLI로 도구 설치/상태/환경변수 확인
  → 혼자 쓰기 충분

Step 4 = 멀티 프로젝트 지원
  → 크로스 드라이브 프로젝트 hooks 관리

Step 5-6 = GUI
  → 브라우저에서 시각적 관리

Step 7 = 완성도
  → 마이그레이션, 패키지화, 문서화
```

---

## 관련 문서

- [01-architecture.md](01-architecture.md) — 전체 아키텍처
- [02-install-strategy.md](02-install-strategy.md) — 플랫폼별 설치 전략
