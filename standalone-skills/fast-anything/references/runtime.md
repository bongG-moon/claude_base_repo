# 공식 실행기와 Rust 포팅

기준 실행기는 fast-anything 1.8.2이다. 사용자가 지정한 경로나 PATH의 도구를 재사용한다. 버전을 모르면 PowerShell 측정이나 포팅 전에 `fast-anything --version`으로 확인한다. Windows x64는 [공식 릴리스](https://github.com/EL4CTEO/fast-anything/releases/tag/v1.8.2)의 `fast-anything-x86_64-pc-windows-msvc.zip`을 SHA-256 확인 후 작업용 도구 폴더에 풀어 쓸 수 있다. 사용자 환경을 자동으로 바꾸지 않는다.

스캔에는 대상 프로그램의 런타임이 필요하다. 포팅에는 Rust와 해당 언어의 빌드 환경이 추가된다. 도구가 부족할 때만 `fast-anything doctor`로 확인한다. Python 스크립트 간이 측정기는 프로파일링만 제공한다.

대표 명령으로 `fast-anything scan --json -- python report.py`처럼 한 번 실행한다. 명령과 로그는 `.fast/`에 남는다. 1.8 이상에서 `time is in callees/I/O`는 자체 실행 비중이 낮은 함수다. 먼저 실제 하위 병목을 확인한다. `port it`은 추천 후보이며 자동 변환 승인이 아니다. 데코레이터로 캐시한 함수는 원본의 캐시 동작을 잃을 수 있으므로 제외한다.

PowerShell 측정은 1.5.0 이상에서 평소 셸에 맞춰 한 가지만 실행한다. Windows PowerShell 5.1은 `fast-anything scan --json -- powershell -File report.ps1`, 7 이상은 `fast-anything scan --json -- pwsh -File report.ps1`을 쓴다. 실행 정책이 막으면 정책을 변경하지 말고 제약을 알린다. `hotspots`의 `blockers`와 실제 입출력, 외부 상태 변경을 확인해 포팅 대상을 고른다.

1. `fast-anything port <id>`로 대표 실행을 재생한다. `.fast/ports/<id>/recordings.jsonl`에는 실제 함수 인자와 결과가 남고, `TASK.md`에도 일부 표본과 원본 코드가 들어간다. 시험 입력을 사용하고 `.fast/`를 통째로 커밋하거나 공유하지 않는다.
2. TASK에 지정된 Rust 파일에 기존 함수와 같은 동작을 구현한다. 한글과 유니코드, 음수와 범위, 결측값, 예외를 유지한다. 재실행할 때 원본 입력과 정답 표본을 유지한다.
3. `fast-anything verify <id>`로 빌드하고 실제 호출 결과가 일치할 때만 `fast-anything enable <id>`로 활성화한다. 다른 활성 포팅이 있는 프로젝트는 격리한 시험 사본에서 진행한다. 아래 검사는 활성 포팅 전체를 다시 검증하며 실패 시 기존 포팅까지 꺼질 수 있다.
4. 1.6.0 이상에서는 `fast-anything check --runs 5 --json`으로 기록 재생과 전체 출력 및 시간 비교를 한 번에 수행한다. 허용할 속도 저하율이 주어진 경우에만 `--max-slowdown 퍼센트`를 붙인다. 구버전은 `fast-anything bench`와 기존 결과 검사를 사용한다. 같은 조건에서 두 명령을 모두 실행할 필요는 없다.

| JSON verdict | 판단 |
|---|---|
| `pass` | 검사 기준 충족. 원본 출력과 산출물이 일치하고 전체 실행 시간 단축이 측정 편차를 벗어날 때만 개선이라고 보고한다. |
| `inconclusive` | 측정 편차 이내이거나 원본 출력 자체가 달라진 경우다. `ok=true`여도 효과 미확인이다. |
| `verification_failed`, `output_mismatch`, `regression`, `error` 또는 판정 누락 | 성공으로 처리하지 않는다. 재생 실패, 출력 차이, 속도 저하, 실행 오류를 구별한다. |

결과가 달라지거나 개선이 확인되지 않으면 `fast-anything status --json`으로 현재 상태를 확인하고 이번에 켠 포팅이 여전히 활성화된 경우에만 `fast-anything disable <id>`로 되돌린다. 측정 조건, 전체 실행 시간과 실제 적용 상태를 함께 전달한다.

이 단계는 현재 Claude Code 대화에서 실행할 수 있다. 별도 에이전트나 MCP 서버 설치는 필요하지 않다.
