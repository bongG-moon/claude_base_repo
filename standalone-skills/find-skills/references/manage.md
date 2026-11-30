# 선택한 스킬 설치와 업데이트

프로젝트를 작업 디렉터리로 선택한다. 공개 GitHub에서 설치할 때는 검토한 버전의 전체 커밋 SHA와 스킬 이름을 사용한다. 아래는 Bash 예시다. PowerShell에서는 명령 앞의 `DO_NOT_TRACK=1`을 빼고 같은 도구 호출의 첫 줄에 `$env:DO_NOT_TRACK='1'`을 둔다.

```text
DO_NOT_TRACK=1 npx --yes skills@1.9.1 add <owner/repository>@<commit-sha> --skill <name> -a claude-code --copy -y --json
```

로컬 폴더는 커밋 대신 해당 경로를 지정한다. 선택한 항목의 설치 상태, 이름, 프로젝트 경로, 검토한 출처를 결과에서 확인해 `/<name>`으로 안내한다. 대상 폴더에 같은 이름의 개인 수정본이 있으면 덮어쓰기 전에 차이를 알려준다. `DO_NOT_TRACK=1`은 사용 통계와 Vercel의 외부 보안 점수 조회를 함께 끈다. 보안 점수가 생략된 결과를 안전 판정으로 표시하지 않는다.

업데이트 확인 요청에는 `DO_NOT_TRACK=1 npx --yes skills@1.9.1 check -p`를 사용한다. 종료코드 하나로 업데이트 유무를 판단하지 않는다. 네트워크나 권한 오류는 확인 실패로 표시한다. 실제 적용 요청의 대상과 변경 내용을 확인하면 `DO_NOT_TRACK=1 npx --yes skills@1.9.1 update <name> -p -y`로 해당 프로젝트의 선택한 스킬만 갱신한다. 커밋 고정 설치는 새 커밋을 검토해 위 설치 명령으로 버전을 지정한다. ZIP으로 설치한 항목은 해당 배포처의 새 ZIP을 비교한다. [공식 명령 안내](https://github.com/vercel-labs/skills/blob/e7fd0e9e52f029fe87729d8185cb8caf7049f678/docs/commands.md)
