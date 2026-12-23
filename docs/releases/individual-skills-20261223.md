# 내 업무 지도에서 같은 목적의 요청을 한 업무로 보기

[전체 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/individual-skills-20261223.zip) | [HTML 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/Claude-Code-Skills-Guide.html) | [Work App 스킬](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/work-app.zip) | [브라우저용 제작기](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.22-work-app)

**기존 사용자는 [내 업무 지도 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/work-context-catalog.zip)만 업데이트하세요.** 나머지 21개 스킬은 [직전 릴리즈](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.22.2-skills)와 동일합니다. 이미 만든 보고서는 그대로 유지됩니다.

## 사용 방법

새 버전을 설치한 뒤 Claude Code에서 다음처럼 요청하세요.

> /work-context-catalog 내 업무를 분석해 줘. 같은 목적의 수정과 재시험을 묶어 업무명을 붙이고, 절차와 판단 기준은 순서도로 보여 줘.

- 현재 대화 모델이 짧은 기록 단서를 읽고 업무의 대상과 목적을 담은 이름을 붙입니다. 예를 들어 월별 정산을 위해 녹화한 절차와 오류 수정, 재시험을 **월별 정산 자료 수집 자동화 녹화 및 테스트**로 묶어 볼 수 있습니다.
- 같은 프로젝트에서도 목적이 달라지면 따로 분류합니다. 근거가 부족한 작업은 미분류로 남깁니다. 각 사례의 판단과 근거는 유지합니다.
- 기본 범위는 현재 Claude Code 프로필의 전체 프로젝트입니다. 한 프로젝트만 보려면 요청에 ‘현재 폴더만’을 추가하세요. 업무명은 실행 성공을 의미하지 않습니다.
- 결과는 `업무현황.html`과 `업무자산.md`에서 확인합니다. 스킬이 자체적으로 다른 모델 서비스에 접속하지 않습니다. 업무 기록을 분석할 수 있는 승인된 환경에서 사용하세요.

## 포함된 스킬

전체 묶음에는 직접 제작한 19개와 외부 스킬을 바탕으로 다듬은 3개가 들어 있습니다. 참고 자료 70건은 가이드에서 출처와 적용 범위를 설명합니다.

| 용도 | 스킬 |
| --- | --- |
| 데이터 조회와 분석 | `oracle-query`, `ehub-query`, `datalake-query`, `excel-to-pipeline`, `variance-analysis` |
| 보고서와 발표자료 | `report-planner`, `report-refresh`, `report-audit`, `html-report`, `presentation`, `huashu-presentation` |
| 업무 정리 | `meeting-actions`, `file-organizer`, `work-context-catalog`, `workflow-review` |
| 업무 앱과 웹 | `work-app`, `web-interface`, `website-rebuild`, `web-api-discovery` |
| 개발과 스킬 제작 | `asset-factory`, `karpathy-guidelines`, `fast-anything` |

[내 업무 지도 스킬](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/work-context-catalog.zip)과 [초보자 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.23-skills/work-context-catalog-guide.html)도 따로 받을 수 있습니다. 개인 선호와 업무 지식은 내 업무 지도에 통합되어 있습니다.

[Desktop Select](https://github.com/bongG-moon/agent-desktop-workflows/releases/latest)와 [제조 Oracle MCP가 포함된 이전 묶음](https://github.com/bongG-moon/claude_base_repo/releases/tag/v1.5.2-skills-20261215)은 별도입니다. 이 릴리즈에는 하네스가 포함되지 않습니다.
