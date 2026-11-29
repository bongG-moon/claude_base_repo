# 공식 실행기와 Rust 포팅

검증한 실행기는 fast-anything 0.9.1이다. PATH에 있으면 바로 호출하고, 사용자가 실행 파일의 경로를 주면 그 경로를 사용한다. Windows x64에서는 공식 릴리스의 `fast-anything-x86_64-pc-windows-msvc.zip`을 작업용 도구 폴더에 풀어 쓸 수 있다. 릴리스 페이지의 체크섬으로 확인한다. 소스 버전과 npm 게시 시점은 다를 수 있다. [버전별 공식 다운로드](https://github.com/EL4CTEO/fast-anything/releases/tag/v0.9.1)

스캔에는 대상 프로그램의 런타임이 필요하다. 포팅에는 Rust와 해당 언어의 빌드 환경이 추가된다. 도구가 부족할 때만 `fast-anything doctor`로 확인한다. Python 스크립트 간이 측정기는 프로파일링만 제공한다.

1. `fast-anything port <id>`로 대표 실행을 재생한다. `.fast/ports/<id>/recordings.jsonl`에는 실제 함수 인자와 결과가 남고, `TASK.md`에도 일부 표본과 원본 코드가 들어간다. 시험 입력을 사용하고 `.fast/`를 통째로 커밋하거나 공유하지 않는다.
2. TASK에 지정된 Rust 파일에 기존 함수와 같은 동작을 구현한다. 한글과 유니코드, 음수와 범위, 결측값, 예외를 유지한다. 재실행할 때 원본 입력과 정답 표본을 유지한다.
3. 프로젝트 폴더에서 `fast-anything verify <id>`로 빌드 및 비교한다. 통과했을 때 `fast-anything enable <id>`를 실행하고 `fast-anything bench`로 원본과 개선본의 **전체 실행 시간과 측정 흔들림**을 비교한다. 이득이 불분명하거나 결과가 달라지면 `fast-anything disable <id>`로 원복한다. 요청 시 `fast-anything report`로 보고서를 남긴다.

이 단계는 현재 Claude Code 대화에서 실행할 수 있다. 별도 에이전트나 MCP 서버 설치는 필요하지 않다.
