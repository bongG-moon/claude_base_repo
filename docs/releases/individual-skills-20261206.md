# Claude Code 개별 스킬과 사용 가이드

[전체 ZIP 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261206/individual-skills-1.5.2-20261206.zip) | [HTML 가이드만 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261206/Claude-Code-Skills-Guide.html) | [통합 업무 지도 받기](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261206/work-context-catalog.zip)

처음 사용한다면 전체 ZIP을 풀고 맨 위의 **Claude_Code_스킬_가이드.html**을 여세요. 요청 예시를 복사하고 필요한 스킬만 골라 설치할 수 있습니다. 단독 HTML은 설명과 예시만 볼 때 사용하세요. 개별 스킬 16개와 별도 도구 2개인 제조 데이터 카탈로그 조회 MCP, Desktop Select를 구분했습니다. 참고 자료 57건은 설치 목록과 별도로 표시합니다.

## 달라진 점

- **내 업무 지도**에서 Claude Code 사용 기록을 업무별로 정리하고 개인 선호와 업무 기준도 관리합니다. 예를 들어 `/work-context-catalog 저장한 수율 계산 기준과 예외를 찾아줘`처럼 요청하면 관련 노트만 확인합니다. 업무 지도에서 발견한 후보는 자동 저장하지 않습니다.
- **업무 방식 점검**에서 반복해서 읽은 자료와 스킬 사용 부담을 살피고, 개선안을 비교할 때 확인할 근거를 안내합니다.
- **업무용 스킬과 도구 제작**은 반복 절차, 독립 실행할 계산, 여러 AI 프로그램이 호출할 기능에 맞춰 스킬, Python, MCP 중에서 선택합니다. MCP 등록과 배포는 별도입니다.
- **HTML 보고서와 발표자료**의 표와 내보내기를 개선했습니다. 외부 웹 화면은 관찰하고 입력 시험은 로컬 화면과 가상 자료를 사용하도록 안내합니다. Huashu 발표자료의 외부 스크립트 실행을 제한했습니다.

## 이전 버전 사용자

`personal-memory`와 `personal-knowledge`는 `work-context-catalog`에 통합했습니다. 기존 Markdown 저장 위치를 그대로 사용합니다. 개별판의 `data-query-demo`와 `find-skills` 제공을 종료했습니다. 다운로드만으로 기존 설치나 저장한 자료가 삭제되지는 않습니다.

기본 하네스는 기존 1.5.2를 유지합니다. [웹 디자인 가이드 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v1.5.2-skills-20261206/web-design-guide.zip)도 별도로 제공합니다. 파일별 SHA-256은 같은 이름의 `.sha256` 파일에서 확인할 수 있습니다.
