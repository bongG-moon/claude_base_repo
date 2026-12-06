# 기억 파일 양식

```markdown
---
title: 주간 보고의 설명 순서
kind: preference
scope: project
status: active
updated: YYYY-MM-DD
---

## 적용할 내용
주간 보고는 결론, 주요 수치, 근거, 다음 조치 순서로 작성한다.

## 적용 범위
이 프로젝트의 주간 보고. 다른 프로젝트에 적용한다는 뜻은 아니다.

## 출처
사용자의 명시적인 저장 요청. 대화 원문은 보관하지 않음.
```

scope는 project 또는 personal, kind는 preference 또는 work-context를 씁니다.
한 파일에는 서로 함께 적용되는 사실만 담습니다. 비활성 항목은 status를 inactive로 바꾸고
조회 때 적용하지 않습니다. 이 표시는 검색 지침이며 자동 실행 장치가 아닙니다.

사용자가 다시 확인할 날짜를 정했을 때만 머리말에 `review_on: 2027-01-15`처럼 기록합니다. 날짜가 지나도 자동으로 만료되지 않습니다. 예를 들어 지난해에 저장한 연간 보고서 선호가 최근에 쓰이지 않았다는 이유만으로 폐기하지 않습니다.

설계 참고 자료는 [oh-my-hermes의 기억 검토 후보](https://github.com/rlaope/oh-my-hermes/blob/46ffba7f037a3eac7c8c7a8446a52a1516ddb61f/CHANGELOG.md)입니다. 기존 근거로 후보만 제시하는 방식을 참고했으며 실행 코드나 기록 수집기는 포함하지 않습니다.
