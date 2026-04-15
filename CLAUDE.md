# ovdr-workplace

OVERDARE 개발팀 AI 도구 워크스페이스 매니저.

## 이 레포가 하는 일

- `workspace.yaml`로 도구(jira-tools, slack-tools 등)와 프로젝트를 관리
- `setup.sh` / `setup.ps1`로 전체 환경 원커맨드 설치
- `dashboard.sh`로 웹 대시보드 (도구/프로젝트/환경변수 관리)
- 프로젝트별 Claude Code hooks를 중앙에서 관리

## 구조

```
scripts/
  workspace_config.py   workspace.yaml CRUD + 플랫폼 감지
  install_tools.py      도구 설치/제거/업데이트
  check_env.py          환경변수 검증
  setup_project.py      프로젝트 등록 + hooks 배포
  migrate_windows.py    Windows > WSL 마이그레이션
  hooks/                hook 스크립트 원본 (중앙 관리)
  dashboard/
    server.py           FastAPI 서버
    index.html          단일 HTML 대시보드
```

## 규칙

- Bash는 진입점만 (setup.sh, dashboard.sh), 모든 로직은 Python
- 심볼릭 링크 사용하지 않음 — 환경변수 + PATH 기반
- workspace.yaml이 단일 진실 소스
- 외부 CDN 의존하지 않음 (오프라인 동작)
- hook 스크립트를 각 프로젝트에 복사하지 않고 scripts/hooks/에서 참조

## 플랫폼

- macOS: bash setup.sh
- WSL: bash setup.sh
- Windows (WSL 없음): powershell setup.ps1
- Windows > WSL 마이그레이션: bash setup.sh --migrate-from-windows

## 관련 문서

- docs/01-architecture.md — 전체 아키텍처
- docs/02-install-strategy.md — 플랫폼별 설치 전략
- docs/03-implementation.md — 구현 로드맵
