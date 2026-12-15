# 내 업무 지도 업데이트와 Claude Code 독립 스킬 21개

[내 업무 지도 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261215/work-context-catalog.zip) | [업무 지도 초보자 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261215/work-context-catalog-guide.html) | [전체 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261215/individual-skills-1.5.2-20261215.zip) | [스킬 가이드 HTML](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261215/Claude-Code-Skills-Guide.html)

업무 지도만 필요하면 **work-context-catalog.zip**을 받아 설치하세요. 전체 ZIP 안의 `skills_zip/work-context-catalog.zip`도 같은 파일입니다. 이미 한쪽에서 설치했다면 다시 설치할 필요가 없습니다.

## 처음 시작하기

설치 후 Claude Code에 `/work-context-catalog 내 업무를 분석해 줘.`라고 입력하세요. 현재 프로필에 남아 있는 모든 프로젝트의 기록이 기본 대상입니다. 특정 폴더만 보려면 “현재 프로젝트만 분석해 줘”라고 요청하세요. Python 코드와 엑셀 수식 대조는 현재 폴더에서 관련 자료가 확인된 업무에 한정합니다.

## 업무현황.html에서 달라진 점

- 요약에서 분석 대상과 포함된 프로젝트 수를 확인합니다. 수집 범위를 열면 읽지 못한 기록을 확인할 수 있습니다.
- 프로젝트별 업무에는 단계나 판단이 이어지는 프로세스를 먼저 보여 줍니다. 단순 요청과 미분류 작업은 목록 아래 한곳에 접어 두고 프로젝트별로 찾아볼 수 있습니다.
- 개인 선호에서 선호가 나온 업무를 누르면 해당 절차가 열립니다. 업무를 특정하기 어려우면 사용자가 명시한 범위까지만 표시합니다.
- 업무 지식은 용어, 계산식, 판단 기준과 예외를 정리한 후보입니다. 저장 기록에서는 과거 스킬과 메모의 저장 응답, 현재 발견한 파일을 구분합니다. 후보는 저장을 요청한 경우에만 문서로 남깁니다.
- “누락 내역을 확인한 뒤 다시 대조”처럼 조건에 따라 되돌아가는 업무의 분기 인식을 보완했습니다.

**업무자산.md**에서도 업무 절차와 근거를 확인할 수 있습니다. 초보자 가이드는 개별 ZIP의 `source/skills/work-context-catalog/references/beginner-guide.html`에도 들어 있습니다. 가상 출고 정산 사례로 탭을 열어 볼 수 있습니다.

## 전체 묶음

전체 ZIP을 푼 뒤 **Claude_Code_스킬_가이드.html**을 열면 필요한 파일을 선택할 수 있습니다. 직접 제작한 스킬 18개, 외부 스킬을 바탕으로 다듬은 스킬 3개, 별도 도구인 제조 Oracle MCP와 Desktop Select 0.4.30을 포함합니다. 참고 자료 70건은 가이드에서 확인할 수 있습니다.

독립 스킬은 하네스 없이 설치할 수 있습니다. 기존 하네스 1.5.2와 [웹 디자인 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261215/web-design-guide.zip)는 이전 릴리즈와 같은 파일입니다. 첨부 파일의 SHA-256 값은 같은 이름 뒤에 `.sha256`이 붙은 파일에서 확인하세요.
