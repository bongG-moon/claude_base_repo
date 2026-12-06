# 설계 참고

반복 업무와 기존 스킬을 함께 살피는 기준은 [Skill Miner](https://github.com/Sagart-cactus/skill-miner/blob/main/skills/skill-miner/SKILL.md), 긴 도구 응답과 반복 읽기를 구분하는 기준은 [TokenTamer](https://github.com/keithmackay/tokentamer/blob/main/references/categories.md)를 참고했다. 점검 지침과 로컬 집계기는 이 패키지에서 독립적으로 구현했다.

현재 세션과 프로젝트 위치는 [Claude Code 스킬의 변수 치환](https://code.claude.com/docs/en/skills#available-string-substitutions)을 사용한다.

[Microsoft SkillOpt](https://github.com/microsoft/SkillOpt)의 실행 기록에서 작은 변경 후보를 찾고 별도 사례에서 결과를 비교하는 원칙을 적용했다. 원본의 최적화 실행기나 야간 작업은 포함하지 않는다.
