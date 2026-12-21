# Claude Code 독립 스킬 22개

[전체 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.22-skills/individual-skills-20261222.zip) | [HTML 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.22-skills/Claude-Code-Skills-Guide.html) | [업무 앱 스킬](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.22-skills/work-app.zip) | [브라우저용 제작기](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.22-work-app)

## 업무 앱 스킬 1.5.2+quick.1

- QUICK에 로그인한 사용자 전체와 지정한 참여자를 구분합니다. ‘테스트용’처럼 대상을 알 수 없는 입력은 다시 확인합니다. 제한 배포에서는 앱 소유자도 허용 대상에 포함되는지 확인하세요.
- 검색과 필터에 맞는 모든 페이지를 CSV로 받거나, 전체 기록을 JSON으로 직접 백업할 수 있습니다. 같은 이름과 양식의 빈 저장소에만 복원합니다. 복원 중에는 다른 입력을 멈추고, 중단되면 실제 반영 건수를 확인하세요.
- 전체 집계 막대 차트와 검색 결과 엑셀 저장을 선택할 수 있습니다. 설문 외 공동 편집 앱에는 파일 첨부를 추가할 수 있습니다. QUICK DB 첨부는 파일당 최대 1MB이며 저장 전 예상 사용량을 확인합니다.
- 앱 소유자 확인에 실패하면 설문 결과와 데이터 관리 메뉴를 닫습니다. 소유자 확인은 화면에 적용됩니다. 기록별 권한 검사가 필요하면 승인된 사내 API를 사용하세요.

## 사용 방법

1. 필요한 스킬의 ZIP을 새 폴더에 풀고 `INSTALL.md`를 따르세요. 기존 설치본에 수정한 파일이 있다면 먼저 백업하세요.
2. Claude Code에 `/work-app 설비 이상을 접수하고 조치 상태를 함께 관리할 현황판을 만들어 줘. 상태별 차트와 검색 결과 엑셀 저장, PDF 첨부도 넣어 줘.`처럼 요청하세요.
3. 참여 범위와 공동 편집 권한을 확인한 뒤 생성한 **`upload.zip`만** QUICK에 올리세요. 기존 배포 앱은 자동으로 변경되지 않습니다. 같은 이름으로 다시 배포하기 전에 기록을 백업하세요.

QUICK DB는 앱당 최대 10MB, 최대 28일입니다. S3 첨부는 승인된 저장소와 별도 설정이 필요하며 원본을 따로 백업하세요. Lake 조회에는 별도 검토한 사내 SDK가 필요하며 이번 배포에는 포함되지 않습니다. QUICK, S3와 Lake는 모의 환경에서 점검했습니다. 실제 권한과 연결은 사내에서 확인하세요.

나머지 21개 스킬 ZIP은 [직전 배포](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.20.2-skills)와 동일합니다. [업무 지도 스킬](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.22-skills/work-context-catalog.zip)과 [초보자 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.22-skills/work-context-catalog-guide.html)도 따로 받을 수 있습니다.
