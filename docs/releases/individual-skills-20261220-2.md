# Claude Code 독립 스킬 22개와 QUICK 설문 취합

[work-app 스킬 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20.2-skills/work-app.zip) | [독립 스킬 전체 묶음](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20.2-skills/individual-skills-20261220-2.zip) | [HTML 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20.2-skills/Claude-Code-Skills-Guide.html) | [브라우저용 제작기](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.20.2-work-app)

## 설문을 만들어 공유하려면

1. `work-app.zip`을 새 폴더에 풀고 `INSTALL.md`에 따라 프로젝트에 설치하세요. 같은 이름의 기존 설치본이 있으면 변경한 내용과 작업 파일을 먼저 백업하세요.
2. Claude Code에서 `/work-app 교육 만족도와 개선할 주제를 묻는 설문을 만들어 줘. 주제는 복수 선택으로 하고 자유 의견도 받아 줘.`처럼 요청하세요. 단일 선택, 복수 선택, 주관식, 필수 여부와 조건부 문항을 지정할 수 있습니다.
3. 참여 대상과 기록 권한을 확인합니다. 기본 저장소는 QUICK DB입니다. 앱을 배포할 때는 새로 생성된 **`upload.zip`** 을 올리고 같은 주소를 공유하세요. 파일 제작과 서버 업로드는 별도입니다.
4. 앱 소유자는 별도 제공된 `work-app-owner.txt`를 본인 QUICK Secrets에 설정합니다. 설문에서 **관리자 결과**를 열면 소유자 확인을 거쳐 집계와 개별 응답을 보고 CSV를 받을 수 있습니다.

## 공유 전에 확인하세요

- 응답자 화면에서는 제출할 때 기존 응답을 불러오지 않습니다. 소유자 확인이 실패하면 결과를 표시하지 않습니다. **이 기능은 앱 화면에 적용되며 DB 직접 접근을 제한하지 않습니다.** 비공개 응답과 민감 자료는 서버에서 권한을 확인하는 승인된 사내 API가 필요합니다.
- QUICK DB는 앱당 최대 10MB, 최대 28일입니다. 앱 파일 보존 기간과 다릅니다. 과제 관리, 점검, 자료 취합은 참여자 간 조회와 수정을 허용하는 경우에 사용하세요.
- 브라우저, PC 파일(SQLite), 임시 저장도 선택할 수 있습니다. 기존 로컬 설문은 문항을 유지해 별도 공유본을 만들 수 있습니다. PC에 있던 기록은 자동으로 옮기지 않습니다.
- 브라우저에서 모의 QUICK으로 참여자 두 명의 제출과 소유자 집계, 권한 거절을 검사했습니다. 운영 배포 전에는 사내 QUICK에서 접근 권한과 저장을 확인하세요.

전체 묶음에는 독립 스킬과 가이드만 들어 있습니다. [내 업무 지도 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20.2-skills/work-context-catalog.zip)과 [업무 지도 초보자 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20.2-skills/work-context-catalog-guide.html)도 따로 받을 수 있습니다. [이전 버전](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.20-skills)은 그대로 유지됩니다.
