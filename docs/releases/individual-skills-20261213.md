# Claude Code 독립 스킬 21개와 사용 가이드

[전체 ZIP 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/individual-skills-1.5.2-20261213.zip) | [HTML 가이드만 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/Claude-Code-Skills-Guide.html) | [내 업무 지도 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/work-context-catalog.zip)

처음 사용한다면 전체 ZIP을 풀고 **Claude_Code_스킬_가이드.html**을 여세요. 업무를 검색하고 요청 예시를 복사한 뒤 필요한 스킬만 선택해 설치할 수 있습니다. 단독 HTML에서는 설명과 예시를 확인할 수 있습니다.

## 새로 추가한 업무 스킬 5개

| 스킬 | 사용하기 좋은 상황 |
| --- | --- |
| [보고서 기획](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/report-planner.zip) | 보고할 결론, 장별 질문과 근거, 필요한 표나 그래프를 정할 때 |
| [보고서 갱신](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/report-refresh.zip) | 기존 양식에서 지정한 값을 최신 자료로 교체할 때 |
| [수치 검증](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/report-audit.zip) | 원자료를 대조해 수치 차이와 확인할 항목을 찾을 때 |
| [증감 분석](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/variance-analysis.zip) | 두 기간의 차이를 항목별 기여도로 나눌 때 |
| [회의 후속 조치](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/meeting-actions.zip) | 회의 내용에서 결정 사항, 담당자, 기한과 미결 사항을 정리할 때 |

## 내 업무 지도와 기존 스킬

- `/work-context-catalog 이 프로젝트의 이전 업무를 목적별로 정리하고 판단 근거를 순서도로 보여줘`처럼 요청하세요. 범위를 지정하지 않으면 현재 Claude Code 프로필에 남아 있는 기록을 대상으로 합니다. 코드와 수식 대조는 현재 프로젝트에 한정합니다.
- 업무현황.html에서 판단 노드를 누르면 연결된 사용자 요청과 Python 조건식, 엑셀 수식을 확인할 수 있습니다. 업무서와 처리 이력이 있으면 분기와 재처리 내역도 정리합니다. 업무자산.md에 절차와 지식 후보를 함께 남깁니다. 개인 기억과 업무 지식은 직접 요청할 때만 저장합니다.
- 조회 결과 미리보기, 엑셀 분석, 보고서와 발표자료 검증, 반복 작업과 호출 부담을 확인하는 업무 방식 점검을 개선했습니다.

## 구성과 설치

전체 ZIP에는 직접 제작한 스킬 18개와 외부 스킬을 기반으로 다듬은 참고용 스킬 3개가 있습니다. 제조 Oracle MCP와 Desktop Select 0.4.30은 별도 도구입니다. 가이드의 참고 자료 70건은 설치 항목과 구분됩니다.

개별 ZIP은 기본 하네스 없이 사용합니다. 기존 하네스 1.5.2 파일과 [웹 디자인 가이드 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261213/web-design-guide.zip)은 이전 릴리즈와 동일하게 제공합니다. 각 다운로드 파일의 무결성은 같은 이름의 `.sha256` 파일로 확인하세요.
