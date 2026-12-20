# 업무 양식과 로컬 화면

업무를 한 문장으로 정리한 뒤 필요한 입력, 조건에 따른 다음 항목, 결과 집계 기준을 정한다. 별도 지정이 없으면 저장은 QUICK DB로 준비한다. 장기 운영 또는 권한 요구를 짧은 데모로 축소하지 않는다.

## 명세

name은 영문 소문자로 시작하는 앱 고유 이름(소문자, 숫자, 하이픈), title은 화면 제목이다. 브라우저 저장에서 같은 이름은 같은 저장 영역을 가리킬 수 있으므로 별개 업무와 시험에는 새 이름을 준다. description은 사용 방법, accent는 흰 글자와 대비가 충분한 강조색이다. days는 운영 일수, sensitive와 privateRows는 민감 자료와 개인별 열람 또는 수정 제한이 필요한 경우 true다.

기본 항목을 그대로 쓸 수 있는 경우 fields를 생략한다.

| kind | 기본 항목 |
|---|---|
| tasks | 과제명, 담당자, 상태, 마감일, 진행 메모 |
| survey | 만족도, 의견 |
| collection | 항목, 수량, 비고 |
| checklist | 점검 항목, 확인 완료, 메모 |

주된 업무에 맞는 kind를 고른다. 화면용 코드를 따로 쓸 필요가 없다.

- survey는 문항을 한 열에 놓는다. QUICK DB 설문에서 결과 탭은 앱 소유자 확인 후에만 열린다. 현재 보이는 필수 문항만 진행률에 반영한다. 만족도 문항에서 매우 만족부터 매우 불만족까지 순서가 명확한 5단계 보기에만 표정을 붙인다. 문구는 그대로 둔다.
- checklist는 대상 입력, 판정 버튼, 조건별 조치, 점검 이력 순으로 배치한다. 건수로 이력을 거른다. 판정은 result, 조치는 해당 보기에 연결한 showIf를 권장한다. 설문과 점검에서 보기 7개 이하인 select는 버튼으로 표시한다.
- tasks에서 과제명은 title, 담당은 owner, 단계는 status(select), 마감일은 due(date), 메모는 memo를 권장한다. 단계 12개까지 칸반과 표를 제공한다. 과제명이나 단계를 식별할 수 없으면 표로 표시한다. 완료 단계가 있는 경우 담당별 완료율을 계산하고 완료된 과제는 지연과 임박 건수에서 뺀다. 원래 없는 단계나 기한을 지어내지 않는다.
- collection은 입력과 자료 비교가 중심이다. 저장 방식이 같아도 업무에 맞게 다른 화면을 선택한다. description에는 업무에 필요한 안내만 적는다. 저장 안내는 기본 제공된다.

다음은 기본 QUICK DB 설문에 문항과 분기를 넣는 예다. 가상 응답이나 개인 기록을 명세에 넣지 않는다.

```json
{
  "name":"tool-feedback","title":"업무 도구 사용 경험","kind":"survey",
  "description":"최근 한 달간 경험을 기준으로 답해 주세요.","accent":"#284E88","days":14,
  "fields":[
    {"id":"used","label":"업무에 사용했나요?","type":"select","options":["사용","미사용"],"required":true},
    {"id":"uses","label":"활용한 업무를 모두 골라 주세요.","type":"multiselect","options":["보고서 작성","자료 분석","회의 준비"],"required":true,"showIf":{"field":"used","equals":"사용"}},
    {"id":"reason","label":"사용을 미룬 이유","type":"textarea","required":true,"showIf":{"field":"used","equals":"미사용"}},
    {"id":"hours","label":"한 주에 절약한 시간","type":"number","showIf":{"field":"used","equals":"사용"}}
  ]
}
```

fields는 기본 양식 전체를 대체한다. 1~80개 항목에 고유한 영문 id, 120자 이내 label, type을 준다. 주관식 단답은 text, 장문은 textarea로 지정한다. 수량은 number, 날짜는 date를 쓴다.

- select는 보기 중 하나를 고른다. options에 보기 1~200개를 지정한다. checkbox의 required는 체크를 강제하므로 예와 아니요 중 응답을 강제할 때는 select를 쓴다.
- 설문에서 여러 보기를 고를 때는 multiselect를 쓰고 options에 보기 2~30개를 지정한다. 모든 보기는 120자 이내로 양끝 공백과 중복을 없앤다. required가 true면 하나 이상 선택해야 한다. 응답은 문자열 배열로 기록하며 미응답은 `[]`이다. 한 응답자가 여러 보기에 집계될 수 있으므로 보기별 건수를 더해 응답자 수로 보고하지 않는다.
- showIf는 앞선 select 보기나 checkbox의 불리언 값과 비교한다. multiselect 문항 자체를 조건에 따라 표시할 수 있지만 다른 문항의 표시 기준으로 쓸 수는 없다. 숨긴 항목은 새 기록에서 제외한다. 검색과 CSV는 필터 적용 목록 기준이다.

## 맞춤 제작과 수정

- 참고 자료는 실행하지 않고 요소의 위계와 색 조합만 살핀다. 글자 크기를 화면 높이에 맞추지 않는다. 기본은 흰 작업 영역과 얇은 구분선, 명확한 선택 표시, 본문 자간 -0.03em, 여러 줄 행간 1.55, 최소 12px이다. 연한 강조색은 가독성을 위해 어둡게 조정한다. 좁은 폭과 키보드를 확인하고 넓은 표만 내부 스크롤을 쓴다.
- 기본 화면은 로컬 Pretendard, 내장 Work App KR, 시스템 글꼴 순이다. Work App KR은 Pretendard에서 자주 쓰는 한글 2,350자 등을 추린 가변 글꼴이다. HTML에 글꼴과 OFL을 포함한다. QUICK 파일 용량에도 포함되므로 공유 준비 때 산출한 크기로 보관 기간을 안내한다.
- QUICK DB 설문은 기본 화면과 명세만 사용한다. 임의 화면으로 소유자 확인을 대체하지 않는다. 그 외 맞춤 요청은 임시 폴더에 `storage: "memory"`로 build하고 .work/ui.js와 .work/ui.css 사본을 편집한다. 최종 build에 원래 저장 설정과 `--view "work-app/.work/view"`를 준다. CONFIG, #app, store.list(), store.add(values), store.update(id, values), store.remove(id)를 사용한다. list의 각 항목은 {id, values}다. 입력은 textContent로 출력한다. 저장 오류는 입력을 유지하고 재조회 후 판단한다. 외부 코드와 임의 전송은 금지한다.
- 생성한 앱 수정 시 원본 .work/config.json, ui.js, ui.css를 작업 사본으로 가져오고 build에 --view와 --out 새 폴더를 준다. 원본을 덮어쓰지 않는다. 기존 id와 값, 조건 분기, 데이터 호환성을 먼저 검토한다. 변경한 화면과 저장을 다시 확인한다.
- 복원은 같은 이름과 같은 양식의 빈 로컬 앱에만 사용한다. 브라우저 데이터는 주소나 프로필 변경 전에 JSON 백업한다. SQLite는 127.0.0.1에서만 실행한다. Ctrl+C 종료 후 .data를 포함한 폴더를 보관한다. 사용자별 권한이나 결재 이력 보장을 로컬 화면만으로 약속하지 않는다.
