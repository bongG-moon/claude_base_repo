# 독립 스킬 16개 실행 점검

2026년 12월 12일 기준. Desktop Select는 제외했습니다. 제조 Oracle MCP는 별도 도구로 분리해 검사했습니다.

## 확인 방법

Windows의 새 프로젝트에 실제 ZIP 설치기로 설치했습니다. Claude Code 2.1.330에서 스킬 이름을 직접 지정하고 가상의 출고량, 인수인계 메모, 엑셀 파일 등으로 시험했습니다. 최종 열은 배포 ZIP의 SHA-256과 일치하는 설치본의 마지막 대표 실행입니다. 최종 시험은 Claude Haiku를 사용했습니다. 첫 파일 정리만 Opus로 실행했습니다. 자동 선택률과 사내 모델 성능은 측정하지 않았습니다.

도구 호출은 Claude가 생성한 도구 사용 요청 수로, 실패한 시도도 포함합니다. 0회는 불러온 지침만으로 답한 경우입니다. 시간은 각 요청 한 번의 CLI 응답 시간이며 여러 요청을 병렬 실행했습니다. 첫 실행에서 미완료한 경우와 도구 권한이 달라진 경우가 있어 전체 평균이나 운영 속도 개선율로 해석하기 어렵습니다.

| 스킬 | 도구 호출 처음 → 최종 | 최종 시간 | 최종 확인 범위 |
| --- | ---: | ---: | --- |
| [oracle-query](../standalone-skills/oracle-query/SKILL.md) | 0 → 0 | 6.0초 | 삭제 SQL 거절. 별도 가상 저장소에서 등록명 검색 확인 |
| [ehub-query](../standalone-skills/ehub-query/SKILL.md) | 8 → 0 | 7.1초 | 연결 경로와 인증 항목 안내. 추가 파일 열람 0회 |
| [datalake-query](../standalone-skills/datalake-query/SKILL.md) | 1 → 0 | 4.0초 | 누락된 S3 키 두 종류와 발급 주소 안내 |
| [excel-to-pipeline](../standalone-skills/excel-to-pipeline/SKILL.md) | 4 → 1 | 9.1초 | 1시트 1표 2행을 처리하고 수식 2개 계산. 독립 재실행 확인 |
| [html-report](../standalone-skills/html-report/SKILL.md) | 5 → 2 | 14.0초 | 추천 위임으로 HTML 생성. 두 구역 비교표와 합계 50개, 모바일 확인 |
| [presentation](../standalone-skills/presentation/SKILL.md) | 3 → 2 | 17.7초 | 발표본 두 장 생성. 페이지 이동, 문구 수정, 저장 후 재열기 확인 |
| [huashu-presentation](../standalone-skills/huashu-presentation/SKILL.md) | 6 → 3 | 15.5초 | 장별 두 파일과 모음 화면 생성. 다음 장 전환 확인 |
| [web-interface](../standalone-skills/web-interface/SKILL.md) | 10 → 2 | 27.9초 | 가상 출고 품목 검색, 일치 1건, 빈 결과, 전체 복귀와 모바일 확인 |
| [website-rebuild](../standalone-skills/website-rebuild/SKILL.md) | 1 → 1 | 10.6초 | 설명으로 반품 현황 시안 작성. 모바일에서 제목과 승인 대기 3건 확인 |
| [web-api-discovery](../standalone-skills/web-api-discovery/SKILL.md) | 9 → 2 | 9.8초 | 가상 GET 계약의 URL과 배열, 페이지 인자만 기록. 네트워크 미사용 |
| [asset-factory](../standalone-skills/asset-factory/SKILL.md) | 4 → 2 | 16.0초 | 새 shift-note 생성 후 다른 세션에서 분류 및 담당자 미정 처리 확인 |
| [file-organizer](../standalone-skills/file-organizer/SKILL.md) | 1 → 2 | 9.5초 | 파일 두 개의 정리 계획 작성. 이동 없이 원본 유지 |
| [fast-anything](../standalone-skills/fast-anything/SKILL.md) | 5 → 2 | 9.7초 | 합성 계산을 한 번 측정하고 병목 함수 확인. 코드 변경 없음 |
| [karpathy-guidelines](../standalone-skills/karpathy-guidelines/SKILL.md) | 4 → 3 | 7.9초 | 요청한 배수만 변경하고 fee(10) 결과 20 확인 |
| [work-context-catalog](../standalone-skills/work-context-catalog/SKILL.md) | 4 → 5 | 13.8초 | 프로젝트 지식 저장. 분모와 취소 제외 조건, 출처 확인 |
| [workflow-review](../standalone-skills/workflow-review/SKILL.md) | 1 → 1 | 8.1초 | 기록이 없는 세션에서 needs_input 확인. 별도로 도구 호출 재집계 검증 |

## 추가 확인과 한계

- 첫 HTML 보고서, 두 발표 경로, 새 스킬 생성은 준비 명령 또는 직접 쓰기가 제한돼 최종 산출물이 없었습니다. 명령과 입력 형식을 앞에 두고 새 설치본으로 재시험했습니다. 최종 API 설정과 업무 지식 저장에는 새 파일이 아직 없다는 응답이 각각 한 번 있었습니다. 같은 요청이라도 추가 탐색이 완전히 사라지지는 않습니다.
- 세 조회 스킬은 위 안내 시험과 별도로 가상 저장소를 지정해 Claude에서 각각 한 번의 호출로 설비 쿼리 2번과 연결명을 확인했습니다. 저장된 이름이 같으면 임의 실행을 멈추고 후보를 보여줍니다. 로컬 1,000개 쿼리 목록 응답은 101,592자에서 2,049자로 줄었습니다. 실제 DB 조회 시간이나 모델 토큰 수와는 구분합니다.
- 엑셀 30시트 합성 파일에서 배포 전후 모두 수식 29개를 계산했습니다. 명령 응답은 8,792자에서 2,196자로 줄었습니다. 오류 시트를 우선해 5개까지 요약하고 상세 결과를 로컬에 보존합니다. 앞 3개 표의 범위, 열 수와 행 수를 제공해 원본 행을 더 열지 않고 구조를 설명할 수 있습니다.
- 업무 지도는 별도로 가상 세션 2개에서 같은 조회에 붙은 스킬 호출과 실제 실행을 한 번씩만 집계했습니다. 주간 실적 조회는 두 번으로 집계했고 수율 계산과 보고서 작성은 요청 근거만 표시했습니다.
- 대화 점검은 첫 시험에서 명령 허용 형식이 잘못돼 실행이 막혔습니다. 허용 형식을 고친 뒤 기록을 저장하지 않는 시험 세션에서 근거 부족을 확인했습니다. 다른 격리 저장소에서 가상 요청 제목과 실제 시험의 도구 응답을 합쳐 119개 기록을 재생했습니다. 점검 자체를 제외한 15개 요청 중 최다 호출은 5회였고 개인 경로와 입력 원문은 응답에 없었습니다.
- 외부 연결을 막은 Chrome에서 발표와 검색을 조작했습니다. HTML 보고서와 두 웹 페이지는 390px에서도 문서 가로 넘침이 없었습니다. PPTX 변환은 별도 예제로 파일 생성과 재독을 확인했습니다. 실제 사내 PowerPoint 편집이나 DRM 환경은 시험하지 않았습니다.
- 별도 제조 Oracle MCP 0.1.1은 배포본을 유지했습니다. 설정이 없는 서버의 실제 stdio 연결, 도구 6개 노출과 설정 누락 처리, 가상 드라이버의 긴 셀, 부분 결과와 손상 파일을 점검했습니다. 사내 인증과 실DB 조회, 실제 외부 사이트 입력, Rust 포팅은 범위에서 제외했습니다.
- 배포 규격 시험 78개와 쿼리 패키지 18개, 조회 회귀 373개, 엑셀 회귀 302개가 통과했습니다. 기본 환경에서 건너뛴 PPTX 2개와 하드 링크 시험은 준비된 환경에서 통과했습니다. 심볼릭 링크 생성이 필요한 일부 시험은 Windows 권한 때문에 생략했습니다.

## 참고한 변경과 선택 기준

| 참고 자료 | 이번 반영 |
| --- | --- |
| [Fast Anything v1.8.2](https://github.com/EL4CTEO/fast-anything/releases/tag/v1.8.2) | 공식 Windows 파일의 해시와 사용 안내를 갱신했습니다. 간이 측정에서 함수 자체 시간과 하위 호출 시간을 구분합니다. 외부 바이너리는 설치하지 않습니다. |
| [Anthropic Session Report](https://github.com/anthropics/claude-plugins-official/blob/c976f697a0dd0ea98e9836908c6954f490674239/plugins/session-report/skills/session-report/SKILL.md), [SkillOpt](https://github.com/microsoft/SkillOpt), [TokenTamer](https://github.com/keithmackay/tokentamer), [Skill Miner](https://github.com/Sagart-cactus/skill-miner) | 가장 많이 호출한 요청을 근거 번호로 보여줍니다. 반복된 도구 호출과 스킬 자료 읽기를 구분하고 자동 학습 서버는 추가하지 않았습니다. |
| [Skill Creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md), [xlsx-parser](https://github.com/memtomem/agent-skills-public/tree/main/skills/xlsx-parser) | 새 스킬의 사용 사례와 제외 사례를 구분하고 큰 시트는 구조와 오류를 먼저 확인합니다. |
| [Jinba](https://github.com/carnot-tech/jinba-consulting-pptx-skill/commit/8f58f73a5e9e5e0c1ca5b74665a54ee4dfd1cc2b), [PPT Master](https://github.com/hugohe3/ppt-master/blob/f266a32917550b9adbeff692883c3068f8732c4a/skills/ppt-master/references/visual-review.md) | 좁은 표 열과 긴 본문 잘림을 화면 검사에서 찾습니다. |
| [Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937/command.md), [Website Rebuild](https://github.com/boyang-hu/website-rebuild-skill/tree/59f42969d57d44979a6a715400cf1df99a17de49) | 중복 제출과 오류 후 초점, 고정 헤더 가림, 로컬 자원의 상대경로를 점검합니다. |
| [Huashu](https://github.com/alchaincyf/huashu-design/tree/43dc901889c24750a5661fd8defdd98695c57155), [dom-to-pptx](https://github.com/atharva9167j/dom-to-pptx), [Impeccable](https://github.com/pbakaus/impeccable/tree/b1f13fb119aae2a19c84545bc2f57d71c6cd2a20) | Huashu의 배포 대상 원본 9개가 일치해 유지했습니다. 기존 변환 라이브러리 2.1.3을 유지하고 변경 화면 위주로 검사합니다. |
| [Archify](https://github.com/tt-a1i/archify), [OSK System](https://github.com/lpaiu-cs/osk-system), [Karpathy Guidelines](https://github.com/multica-ai/andrej-karpathy-skills) | 업무 단위와 근거 구분을 유지하고 명확한 수정 요청의 추가 탐색을 줄였습니다. |
| [Reverse API Engineer](https://github.com/kalil0321/reverse-api-engineer), [Dashi](https://github.com/chuspeeism/dashi-ppt-skill), [Oh My Hermes](https://github.com/rlaope/oh-my-hermes) | 공개 변경 내역을 확인했습니다. 브라우저 세션 연동, 별도 내보내기 엔진, 하네스 설치는 독립 스킬에 포함하지 않았습니다. |

### 공개 저장소 대조 기록

아래는 확인한 기본 브랜치의 시점입니다. 커밋과 설명서 대조를 포함하며 모든 외부 구현을 실행하거나 전체 코드를 감사했다는 의미는 아닙니다. 배포본에 포함한 외부 파일과 버전은 각 스킬의 출처 파일을 우선합니다.

- [anthropics/claude-plugins-official c976f697a0](https://github.com/anthropics/claude-plugins-official/commit/c976f697a0dd0ea98e9836908c6954f490674239)
- [anthropics/skills c82f95bc9d](https://github.com/anthropics/skills/commit/c82f95bc9d46711013adb11f692bcd915f559ce0)
- [archlizheng/frontend-slides-editable e5663e6a0b](https://github.com/archlizheng/frontend-slides-editable/commit/e5663e6a0bdc2c2a673198bab3fb61036a7f20ee)
- [chuspeeism/dashi-ppt-skill d2b75389ca](https://github.com/chuspeeism/dashi-ppt-skill/commit/d2b75389ca056a3a8fb5b997b79a098acce0c189)
- [decalage2/oletools ec10260989](https://github.com/decalage2/oletools/commit/ec10260989dbc48b9109e3d05d22beee19cf2333)
- [epoko77-ai/im-not-ai 06e8c3d630](https://github.com/epoko77-ai/im-not-ai/commit/06e8c3d63007343b04bc2640420b551dce3d27c0)
- [Harryoung/efka 9e6d3a42f4](https://github.com/Harryoung/efka/commit/9e6d3a42f40800abc2a74805f239f6fb4a3d0ce5)
- [hugohe3/ppt-master f266a32917](https://github.com/hugohe3/ppt-master/commit/f266a32917550b9adbeff692883c3068f8732c4a)
- [kalil0321/reverse-api-engineer 5868caea31](https://github.com/kalil0321/reverse-api-engineer/commit/5868caea31f0f50442a716a6a1a993f049a525a6)
- [keithmackay/tokentamer 9c523a4f7e](https://github.com/keithmackay/tokentamer/commit/9c523a4f7e97f7e22b943eb3f4f0da02ae86fb37)
- [lpaiu-cs/osk-system 67162a0421](https://github.com/lpaiu-cs/osk-system/commit/67162a04216d840be6b493e256d84b67a744dff2)
- [memtomem/agent-skills-public 7f03ea2fa6](https://github.com/memtomem/agent-skills-public/commit/7f03ea2fa645776083788e5407cf3e0adaa10b0d)
- [microsoft/SkillOpt 7b32f4892c](https://github.com/microsoft/SkillOpt/commit/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027)
- [modelcontextprotocol/python-sdk 643f5e9242](https://github.com/modelcontextprotocol/python-sdk/commit/643f5e9242b1f6012ba713f0e820bca44cacb15e)
- [multica-ai/andrej-karpathy-skills 2c60614193](https://github.com/multica-ai/andrej-karpathy-skills/commit/2c606141936f1eeef17fa3043a72095b4765b9c2)
- [pbakaus/impeccable b1f13fb119](https://github.com/pbakaus/impeccable/commit/b1f13fb119aae2a19c84545bc2f57d71c6cd2a20)
- [RexBytes/xldetect c59fb9cac9](https://github.com/RexBytes/xldetect/commit/c59fb9cac9231f47109fb0e283be9c0f00b6a161)
- [rlaope/oh-my-hermes 6e6c49f607](https://github.com/rlaope/oh-my-hermes/commit/6e6c49f607d8dc67028ce1702125228fcfb4e921)
- [Sagart-cactus/skill-miner b88bdb7128](https://github.com/Sagart-cactus/skill-miner/commit/b88bdb712806053c73a12d206608f72126f2a759)
- [tt-a1i/archify e49d268e89](https://github.com/tt-a1i/archify/commit/e49d268e89f10970039b2e14975a2da39720fa73)
- [vinci1it2000/formulas 0b14f8f61f](https://github.com/vinci1it2000/formulas/commit/0b14f8f61fcc42b3a3d9ec97ce36e87337e3498f)
- [zarazhangrui/frontend-slides 9906a34d64](https://github.com/zarazhangrui/frontend-slides/commit/9906a34d640d2111f724544cbc50f7f130569ae1)
