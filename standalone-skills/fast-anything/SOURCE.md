# 출처

EL4CTEO/fast-anything v1.8.2, 커밋 `27cb75353acedd90265336cb78297d2052f60275`의 [원본 스킬](https://github.com/EL4CTEO/fast-anything/blob/27cb75353acedd90265336cb78297d2052f60275/skills/fast-anything/SKILL.md)과 [검사 코드](https://github.com/EL4CTEO/fast-anything/blob/27cb75353acedd90265336cb78297d2052f60275/src/check.rs)를 기준으로 PowerShell 측정, 실제 호출 재생, 전체 명령 비교와 원복을 안내한다. 원본의 MIT 또는 Apache-2.0 중 [MIT](SOURCE_LICENSE)를 적용한다.

공식 Windows x64 ZIP의 SHA-256은 `4c0fc574f63370ff765618a1dcb33f26cbcc518ca66ed3504e067b60cef3390d`이다. 공식 바이너리와 MCP 서버는 이 ZIP에 포함하지 않는다. 내장 Python 간이 측정기는 별도로 작성한 표준 라이브러리 도우미다.

[릴리스 변경점](https://github.com/EL4CTEO/fast-anything/releases)에서 함수 자체 시간과 하위 호출 대기의 구분을 반영했다. 간이 측정기는 공식 도구의 이식 가능 판정을 흉내 내지 않는다.
