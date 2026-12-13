# 웹 조사와 적용 범위

2026-11-04 기준 설계에 2026-12-06 변환기와 화면 검사 변경을 반영했습니다. 실행할 때마다 웹을 검색하는 지침이 아닙니다.

- [Frontend Slides](https://github.com/zarazhangrui/frontend-slides/tree/9906a34d640d2111f724544cbc50f7f130569ae1): 자유 HTML/CSS 제작, 장표 단위 가독성과 화면 맞춤을 참고했습니다.
- [Frontend Slides Editable](https://github.com/archlizheng/frontend-slides-editable/tree/e5663e6a0bdc2c2a673198bab3fb61036a7f20ee): 콘텐츠와 편집 UI 분리, 개체 이동/크기, 되돌리기, 장표 순서와 저장 방식을 참고했습니다.
- [Frontend Slides 편집기 분리판](https://github.com/wengzige/frontend-slides/tree/372a7570a50bd19253570e6229cef5caddca4d27): 일반 DOM을 유지하고 편집한 속성만 기록하는 방식을 참고했습니다.
- [Huashu Design](https://github.com/alchaincyf/huashu-design/tree/b2460b031c33ff32d2bf3b97263527daa231e4de): 참고 스타일 관찰과 HTML을 시각적 정본으로 유지하는 원칙을 참고했습니다.

새 `slides.py`와 `html-deck-editor.*`는 위 설계 원칙을 참고한 독자 코드입니다. 원본 편집기 코드를 복사하거나 상시 후크, 자동 버전 조회, 외부 폰트/미디어 fetch를 포함하지 않습니다.

선택형 PPTX 내보내기는 [dom-to-pptx](https://github.com/atharva9167j/dom-to-pptx)의 공식 npm 2.1.3 번들을 사용합니다. MIT 라이선스, 버전과 SHA-256은 `assets/vendor/dom-to-pptx/`에 포함합니다. 기존 로컬 브라우저에서 번들 API를 호출합니다. 별도 브라우저 자동 설치와 [원본 슬라이드를 유지하는 템플릿 병합](https://github.com/atharva9167j/dom-to-pptx/blob/7ba6a368106a362d182201015d762781caad34e7/docs/template-support.md)은 사용하지 않습니다. SVG는 그림이며 네이티브 차트 데이터로 변환된다는 뜻이 아닙니다.

[Jinba의 두 열 균형 점검](https://github.com/carnot-tech/jinba-consulting-pptx-skill/commit/3a76687b639de8d7794844e4c27e5e09fb586d38)은 큰 글 중심 비교 구획에만 권고로 반영했습니다. [PPT Master의 줄바꿈 방지 원칙](https://github.com/hugohe3/ppt-master/commit/5860bbe22076339160a73f200a0ea02b382fe6ef)은 숫자와 단위를 붙여 읽는 데 적용했습니다.

Dashi의 최신 [PPTX 엔진 라이선스](https://github.com/chuspeeism/dashi-ppt-skill/blob/21dc7e5fc8c3a0d7f6a94948153dd1ee954f4e64/skills/dashi-ppt/project/packages/html-deck-to-pptx/LICENSE)는 별도 추출 사용을 제한하므로 제품에 복사하지 않았습니다. 공식 도구 자체의 비교 실행과 엔진을 분리해 배포하는 것은 다릅니다.

## 2026-12-12 배포본 점검

- [Jinba 표 가독성 점검](https://github.com/carnot-tech/jinba-consulting-pptx-skill/commit/8f58f73a5e9e5e0c1ca5b74665a54ee4dfd1cc2b)을 참고해 실제 줄바꿈이 있는 한글 표의 좁은 열을 별도 경고합니다. [PPT Master 화면 점검](https://github.com/hugohe3/ppt-master/blob/f266a32917550b9adbeff692883c3068f8732c4a/skills/ppt-master/references/visual-review.md)의 글상자 내부 잘림 항목을 긴 본문에도 적용합니다. 코드와 라이선스 대상 자산은 가져오지 않았습니다.
- [Huashu Design](https://github.com/alchaincyf/huashu-design/tree/43dc901889c24750a5661fd8defdd98695c57155)은 독립 발표 스킬에 보존한 9개 파일의 Git 객체가 동일합니다. Frontend Slides 세 원본 및 dom-to-pptx 2.1.3도 이미 반영된 버전과 동일합니다.
- [Impeccable](https://github.com/pbakaus/impeccable/tree/b1f13fb119aae2a19c84545bc2f57d71c6cd2a20)의 부분 수정 범위 유지 원칙만 적용합니다. 브랜드나 사실을 바꾸지 않으며 추가 생성 단계와 설치기를 도입하지 않습니다.
