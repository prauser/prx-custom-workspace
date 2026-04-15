# 01. 아키텍처

> 상태: 설계 확정 | 2026-04-08

---

## 목적

OVERDARE 개발팀의 AI 도구 워크스페이스를 구성하고 관리하는 메타 패키지.
분산된 도구 레포들(jira-tools, slack-tools, agentlens 등)의 설치, 환경설정, 프로젝트별 hooks 배포를 한 곳에서 관리한다.

---

## 시스템 전체 맵

```
═══════════════════════════════════════════════════════════════════
  워크스트림 A: 전사 지식관리 (Central, 서버)
═══════════════════════════════════════════════════════════════════

  [Slack/Jira/Wiki] ──polling──> [context-central Orchestrator]
                                      │
                    ┌─────────────────┤────────────────────┐
                    v                 v                    v
              [Collector]      [Q&A Agent]          [Curator/Improver]
              jira-tools       Claude API            Claude Code
              slack-tools      knowledge/ 읽기       knowledge/ 쓰기
              s3-tools
                    │                 │                    │
                    └────────> [knowledge-store (Git)] <──┘
                                      │
                              [MCP Server HTTP]
                                      │
                              ┌───────v───────┐
                              │ Local Claude   │ <─ 개발자 각자
                              │ Code           │
                              └───────────────┘

═══════════════════════════════════════════════════════════════════
  워크스트림 B: 로컬 구현 워크플로우
═══════════════════════════════════════════════════════════════════

  claude-workshop/claude-config/ ──deploy.sh──> ~/.claude/
       commands/spec-plan.md, impl.md
       agents/implementer.md, reviewer.md, ...

  /spec-plan TICKET  >  plan.md 생성
  /impl TICKET       >  implementer > reviewer > integrator
       │                         │
       │  Hooks (자동):          │
       │  log-agent-usage.sh     v
       │  log-file-change.sh   impl-logs/{repo}/{ticket}/
       │  sync-logs.sh
       │
       v
  agentlens ──파싱──> Workspace Dashboard (로컬)

═══════════════════════════════════════════════════════════════════
  ovdr-workplace = 위 모든 것의 설치/관리/대시보드
═══════════════════════════════════════════════════════════════════
```

---

## 관리 대상 레포

### tools (로컬 설치)

| 레포 | 카테고리 | 타입 | 설명 |
|------|---------|------|------|
| jira-tools | core | python-cli | Jira/Confluence CLI |
| slack-tools | core | python-cli | Slack CLI |
| agentlens | core | python-lib+cli | Claude Code 세션 JSONL 파서 |
| s3-tools | optional | python-cli | MinIO/S3 CLI |
| greenhouse-tools | optional | python-cli | 채용 관리 CLI |

향후 추가 가능: teamcity-tools, ...

### infra (로컬 설치하지 않음, 참조만)

| 레포 | 타입 | 설명 |
|------|------|------|
| context-central | remote-server | 전사 지식관리 (자체 에이전트 + MCP + Dashboard) |
| context-master | remote-server | 레거시 Slack 봇 (운영 중) |
| impl-logs | data-repo | 구현 워크플로우 로그 저장소 |
| claude-workshop | config-repo | Claude Code 설정 관리 + ~/.claude/ 배포 |

---

## agentlens 역할 명확화

agentlens는 로컬과 Central 양쪽에서 사용하지만, **각자의 세션만 파싱하며 서로의 raw 세션은 공유하지 않는다.**

```
 ┌──────────────────────────────────────────────────────────┐
 │                    agentlens (파서 라이브러리)              │
 │          "Claude Code 세션 JSONL > 구조화된 데이터"         │
 └──────────┬───────────────────────────────────┬───────────┘
            │                                   │
   ┌────────v────────┐                ┌─────────v─────────┐
   │  로컬 머신       │                │  context-central   │
   │                  │                │  (서버)             │
   │  대상:           │                │  대상:              │
   │  내 Claude Code  │                │  Central 자체       │
   │  세션 로그       │                │  에이전트 세션 로그  │
   │                  │                │  (Curator/Improver/ │
   │  용도:           │                │   Q&A/Notifier)    │
   │  - alens CLI로   │                │                    │
   │    내 작업 디버깅 │                │  용도:              │
   │  - 토큰/비용 확인│                │  - 자가개선 입력    │
   │  - impl-logs에   │                │  - 사람이 리뷰     │
   │    메트릭 기록    │                │  - 품질 추적       │
   └──────────────────┘                └────────────────────┘
```

로컬 CC와 Central 간의 통신 추적은 MCP call-log로만:

```jsonl
{"ts":"2026-04-08T10:23:45+09:00","tool":"get_project_context","args":{"project":"OVDR"},"response_summary":"5 tickets, 2 decisions","latency_ms":320}
```

---

## ovdr-workplace 구조

```
ovdr-workplace/
├── workspace.yaml              <- 설정 파일 (사용자 편집)
├── .env                        <- 통합 환경변수 (gitignore)
├── .env.example                <- 템플릿
├── setup.sh                    <- macOS/WSL 진입점 (얇은 셸, Python 위임)
├── setup.ps1                   <- Windows 진입점
├── dashboard.sh                <- macOS/WSL 대시보드 실행
├── dashboard.ps1               <- Windows 대시보드 실행
│
├── scripts/
│   ├── install_tools.py        <- 도구 설치/제거/업데이트/상태
│   ├── check_env.py            <- 환경변수 검증
│   ├── setup_project.py        <- 프로젝트 등록 + hooks 배포
│   ├── migrate_windows.py      <- Windows > WSL 마이그레이션
│   ├── workspace_config.py     <- workspace.yaml CRUD (공통 모듈)
│   ├── hooks/                  <- hook 스크립트 원본 (중앙 관리)
│   │   ├── log-agent-usage.sh
│   │   ├── log-file-change.sh
│   │   ├── pre-commit-format.sh
│   │   └── sync-logs.sh
│   └── dashboard/
│       ├── server.py           <- FastAPI (모든 스크립트를 API로 노출)
│       └── index.html          <- 단일 HTML 대시보드
│
└── docs/
    ├── 01-architecture.md      <- 이 문서
    ├── 02-install-strategy.md  <- 설치 전략 (플랫폼별)
    └── 03-implementation.md    <- 구현 로드맵
```

---

## 설계 원칙

1. **스크립트 = headless API, GUI = API의 프론트엔드.** 모든 기능은 Python 함수로 구현하고, CLI와 GUI 모두 같은 함수를 호출한다.
2. **Bash는 얇은 진입점, 로직은 Python.** 크로스 플랫폼 문제를 최소화한다.
3. **workspace.yaml이 단일 진실 소스.** 도구 목록, 프로젝트 목록, 환경변수 요구사항이 모두 여기에.
4. **Hook 스크립트는 중앙 관리.** 각 프로젝트에 복사하지 않고 ovdr-workplace/scripts/hooks/에서 참조한다.
5. **심볼릭 링크를 쓰지 않는다.** WSL <> Windows 드라이브 간 불안정. 환경변수 + PATH 기반으로 해결.

---

## 관련 문서

- [02-install-strategy.md](02-install-strategy.md) — 플랫폼별 설치 전략
- [03-implementation.md](03-implementation.md) — 구현 로드맵
