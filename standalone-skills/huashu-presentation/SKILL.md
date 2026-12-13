---
name: huashu-presentation
description: Huashu 방식이나 엔진을 지정했거나 장별 HTML 발표 폴더를 PPTX로 변환할 때 사용합니다. 문구와 도형을 한 HTML 파일에서 편집하는 발표는 presentation이 담당합니다.
---

# Huashu 기반 한국어 발표자료

사용자의 내용과 참고 디자인에서 HTML 발표자료를 먼저 만들고, 요청된 PPTX를 같은 HTML에서 내보낸다. Huashu Design의 MIT 코드를 선별한 한국어 발표판이며 원본 전체 제품과 기능이 같지는 않다.

아래 참고 자료의 `<SKILL>`은 `${CLAUDE_SKILL_DIR}`이다. 기본 1920×1080은 문서마다 `<section class="slide">` 하나를 넣는다. 첫 동작은 장별 HTML 작성이다. 소스 코드와 출력 폴더를 미리 읽지 않는다. 폴더 이동, 변수 할당, 설치 경로 검색 없이 아래 절대경로 명령을 단독 실행한다. 장마다 `--slide`를 순서대로 추가한다. `ok:true`의 `outputPath`만 발표 화면으로 전달한다. 막히면 원인과 장별 원본 위치를 알리고 index를 직접 쓰지 않는다.

```text
python -X utf8 -B "${CLAUDE_SKILL_DIR}/scripts/build_index.py" --slide "huashu-presentation/outputs/slides/01.html" --slide "huashu-presentation/outputs/slides/02.html" --output "huashu-presentation/outputs/index.html"
```

참고 HTML을 브라우저에서 직접 실행하지 않는다. 발표용 장은 로컬 이미지와 CSS, 정적 SVG로 작성한다. 모음 화면과 기본 PPTX 변환은 장 안의 스크립트를 실행하지 않는다. 장을 수정하면 모음 화면을 새로 만든다.

1. 내용, 청중, 참고 자료와 기존 승인 범위를 확인한다. 참고 양식에서 한 방향을 잡고 제작한다. 비교 시안은 요청받을 때 준비한다. 이미 선택한 방향이나 사용자의 즉시 제작 요청을 존중하고 승인 대화를 반복하지 않는다.
2. 완전한 HTML 하나에 `<section class="slide">` 한 장을 1920×1080 고정 크기로 작성한다. 다른 크기나 공유 ZIP은 [발표자료 제작](references/presentation-workflow.md)을 참고한다. 기본은 장별 HTML과 `scripts/build_index.py`로 만드는 발표 화면이다. 한 화면에 한 장을 표시하고 이전/다음 버튼, 좌우 키와 페이지 번호를 제공한다. 전체 보기는 별도로 열고 인쇄에는 전 장을 포함한다. JSON 페이지 역할이나 디자인 템플릿을 강제하지 않으며 원본 표, 단위와 수치를 보존한다.
3. PPTX가 필요하면 [실행과 검증](references/export.md)을 읽고 `scripts/export_pptx.py`를 실행한다. 이 어댑터는 [원본 pptx_from_rendered.py](upstream/scripts/pptx_from_rendered.py)의 DOM 추출, 도형 생성과 텍스트 대조를 그대로 사용한다. 별도 PPTX를 수작업으로 다시 그리지 않는다.
4. HTML 전 장을 실제 화면으로 확인하고, PowerPoint를 사용할 수 있으면 PPTX도 열어 숫자, 줄바꿈, 표와 흐름도를 비교한다. XML 텍스트 보존과 실제 화면 보존, 개체 존재와 편집 저장 검증을 구분해서 전달한다. 사용자가 첫 초안만 요청하면 수정 없이 관찰 결과를 보고한다.

HTML과 PPTX, 필요한 로컬 자원 및 확인한 한계를 함께 전달한다. SVG와 canvas는 이미지가 되며 네이티브 표나 데이터 차트를 생성하지 않는다. 브라우저에서 개체를 드래그하는 범용 편집기는 포함하지 않는다. 글꼴은 설치된 것을 사용하고 자동 다운로드하지 않는다.

원본 저작권과 선택 파일의 해시는 [출처 기록](upstream/provenance.json), 라이선스는 [MIT License](upstream/LICENSE)에 있다. `upstream/SKILL.md.txt`는 원문 바이트를 보존한 기록용 파일이다. 제작 시 전체 원문을 로드하거나 그 안의 다른 분야 기능, 개인 학습, 설치 및 후크 지시를 실행하지 않는다.
