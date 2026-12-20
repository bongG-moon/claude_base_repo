# Claude Code 독립 스킬 22개

[전체 묶음 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20-skills/individual-skills-20261220.zip) | [스킬 가이드 HTML](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20-skills/Claude-Code-Skills-Guide.html) | [work-app 스킬 ZIP](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20-skills/work-app.zip)

## 이번 변경

- `/work-app`으로 설문, 과제 관리, 현장 점검, 자료 취합 앱을 만듭니다. 설문은 응답과 결과를 분리하고 과제는 보드와 표로 전환합니다. 점검은 판정에 따라 추가 입력란을 열고 취합은 표를 중심으로 구성합니다.
- 앱을 만들기 전에 브라우저 저장, PC 파일 저장(SQLite), 임시 사용 중 어떤 방식이 적합한지 확인합니다. 로컬 기록은 다른 사람과 자동으로 공유되지 않습니다.
- QUICK 공유본은 따로 요청할 때만 저장소와 보관 기간 등을 확인해 준비합니다. 자동 업로드나 비밀키 등록은 하지 않습니다.
- [브라우저용 Work App 제작기](https://github.com/bongG-moon/claude_base_repo/releases/tag/v2026.12.20-work-app)도 별도로 제공합니다. 네 가지 기본 양식을 설치 없이 편집하고 HTML로 내려받을 수 있습니다.

## 필요한 스킬만 설치하기

1. 전체 묶음을 풀고 `Claude_Code_스킬_가이드.html`을 엽니다. 사용 예시를 확인하고 필요한 스킬의 ZIP을 고릅니다. 개별 ZIP을 받았다면 바로 다음 단계로 이동합니다.
2. 개별 ZIP을 새 폴더에 풀고 `INSTALL.md`에 따라 업무 폴더에서 `python -X utf8 "압축해제폴더/install_skill.py"`를 실행합니다. 설치 위치를 확인합니다.
3. Claude Code에서 `/work-app 팀 개선 과제를 담당자와 기한별로 관리할 보드를 만들어줘`처럼 요청합니다.

[내 업무 지도 스킬](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20-skills/work-context-catalog.zip)과 [초보자용 업무 지도 가이드](https://github.com/bongG-moon/claude_base_repo/releases/download/v2026.12.20-skills/work-context-catalog-guide.html)도 개별로 받을 수 있습니다.

이번 배포 파일에는 독립 스킬과 가이드만 담았습니다. 설치에는 각 스킬의 ZIP을 사용하세요. GitHub가 자동으로 제공하는 Source code에는 저장소 전체가 포함됩니다. [이전 버전](https://github.com/bongG-moon/claude_base_repo/releases/tag/v1.5.2-skills-20261215)은 그대로 유지합니다.
