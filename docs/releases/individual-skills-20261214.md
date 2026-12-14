# Claude Code 독립 스킬 21개와 사용 가이드

[전체 ZIP 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261214/individual-skills-1.5.2-20261214.zip) | [HTML 가이드만 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261214/Claude-Code-Skills-Guide.html) | [내 업무 지도 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261214/work-context-catalog.zip)

처음 사용한다면 전체 ZIP을 풀고 **Claude_Code_스킬_가이드.html**을 여세요. 업무를 검색하고 요청 예시를 복사한 뒤 필요한 스킬만 선택해 설치할 수 있습니다. 단독 HTML에서는 설명과 예시를 확인할 수 있습니다.

## 내 업무 지도에서 달라진 점

- `/work-context-catalog 이 프로젝트의 업무를 목적별로 묶어 줘. 반복 요청은 횟수를 남기고, 판단이 갈리는 지점을 순서도로 보여 줘.`처럼 요청해 보세요.
- **요약**에서 주요 업무를 고르면 프로젝트별 절차와 판단 근거로 이동합니다. 공통 단계는 한 번만 표시합니다. 해당 업무서와 근거가 일치하면 원래 순서도와 처리 이력으로 연결합니다.
- 지도 생성, 단순 인사, 진행 확인, 도구 준비만 한 기록은 업무 수에서 제외합니다. 같은 대상과 동작을 다시 요청하면 한 항목에 횟수와 근거를 남깁니다. 한 번만 요청한 업무도 따로 볼 수 있습니다.
- 개인 선호와 업무 지식을 별도 탭으로 나눴습니다. 같은 대화에 나왔다는 이유만으로 서로 다른 업무에 기준을 연결하지 않습니다. 저장 근거는 대상과 세션별로 묶어 펼쳐 볼 수 있습니다.
- 업무현황.html에서 연결된 요청과 Python 조건식, 엑셀 수식을 확인할 수 있습니다. 업무자산.md에는 절차와 지식 후보가 함께 들어 있습니다.

범위를 생략하면 현재 Claude Code 프로필의 기록을 살펴봅니다. 코드와 수식 대조는 현재 프로젝트에 한정합니다. 분류는 기록에 남은 근거에 따라 달라질 수 있습니다. 개인 선호와 업무 지식은 요청한 항목만 저장합니다.

## 구성과 설치

전체 ZIP에는 직접 제작한 스킬 18개와 외부 스킬을 기반으로 다듬은 참고용 스킬 3개가 있습니다. 제조 Oracle MCP와 Desktop Select 0.4.30은 별도 도구입니다. 가이드의 참고 자료 70건은 설치 항목과 구분됩니다.

개별 ZIP은 기본 하네스 없이 사용합니다. 기존 하네스 1.5.2 파일과 [웹 디자인 가이드 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261214/web-design-guide.zip)은 이전 릴리즈와 동일하게 제공합니다. 각 다운로드 파일의 무결성은 같은 이름의 `.sha256` 파일로 확인하세요.
