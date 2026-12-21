"""Formatting and dependency closure for platform Skill packages."""
from __future__ import annotations
import hashlib
import json
import posixpath
import re
from pathlib import Path, PurePosixPath

EXTRAS = {
    'presentation': ['skills/company-agent/references/business-protection.md', 'skills/company-agent/references/output-delivery.md'],
    'html-report': ['skills/company-agent/references/business-protection.md', 'skills/company-agent/references/output-delivery.md', 'skills/presentation/references/image-review.md', 'skills/presentation/references/reference-inputs.md'],
    'file-organizer': ['skills/company-agent/references/business-protection.md'],
    'platform-mcp-builder': ['skills/asset-factory'],
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def source_files(slug, info, tree):
    source = info['sourceDir'].replace('\\', '/')
    if Path(source).is_absolute():
        raise ValueError("sourceDir must be repo-relative")
    prefix = source.rstrip('/') + '/'
    # Original paths remain unchanged inside source/, so sibling references work.
    available = {p.removeprefix('company-agent-plugin/'): (p, b)
                 for p, b in tree.items() if p.startswith('company-agent-plugin/')}
    if source.startswith('standalone-skills/'):
        # A portable adaptation replaces the entire skill, not merely files with
        # matching names; do not leak unused Company-only references/scripts.
        available = {p: value for p, value in available.items()
                     if not p.startswith('skills/' + slug + '/')}
    for p, raw in tree.items():
        if p.startswith(prefix):
            available[f'skills/{slug}/' + p[len(prefix):]] = (p, raw)
    selected = {}

    def add(path):
        matches = [p for p in available if p == path or p.startswith(path.rstrip('/') + '/')]
        if not matches:
            raise ValueError('Missing dependency: ' + path)
        for p in matches:
            parts = PurePosixPath(p).parts
            if any(x.startswith('.') or x in {'__pycache__', 'tests'} for x in parts):
                continue
            if p.endswith(('runtime-source.json', '시험안내.md', '.pyc')):
                continue
            selected[p] = available[p]

    add('skills/' + slug)
    implicit_extras = [] if source.startswith('standalone-skills/') else EXTRAS.get(slug, [])
    for extra in implicit_extras + info.get('packaging', {}).get('includeAdditionalPaths', []):
        add(extra)
    for name in info.get('packaging', {}).get('runtimeModules', []):
        if not re.fullmatch(r'[a-z_]+\.(?:py|js)', name):
            raise ValueError('Invalid portable module: ' + name)
        src = 'company-agent-plugin/scripts/company_agent/' + name
        if src not in tree:
            raise ValueError('Missing portable module: ' + name)
        selected[f'skills/{slug}/scripts/visual_engine/{name}'] = (src, tree[src])
    add('THIRD_PARTY_NOTICES.md')
    add('licenses')
    # Follow actual local Markdown/backtick references recursively. Runtime command
    # names and illustrative paths that do not exist in Git are not invented.
    scanned = set()
    resolved = []
    while pending := [p for p in selected if p.endswith('.md') and p not in scanned]:
        for p in pending:
            scanned.add(p)
            text = selected[p][1].decode('utf-8-sig')
            refs = re.findall(r'\]\(([^)]+)\)', text)
            markdown_refs = set(refs)
            # Shared legal/provenance text mentions repository paths as history,
            # not runtime dependencies. Keep its bytes and explicit links, while
            # avoiding unrelated skill files from illustrative backtick paths.
            if p != 'THIRD_PARTY_NOTICES.md' and not p.startswith('licenses/'):
                refs += re.findall(r'`([^`\n]+)`', text)
            for ref in refs:
                ref = ref.split('#')[0].strip().strip('<>')
                if not ref or '://' in ref or '<' in ref or re.search(r'\s', ref):
                    continue
                path = posixpath.normpath(posixpath.join(posixpath.dirname(p), ref))
                # Backtick paths in instructions can be rooted at the loaded
                # skill folder. Markdown hyperlinks remain document-relative.
                root_path = 'skills/' + slug + '/' + ref
                if (ref not in markdown_refs and path not in available and path not in selected
                        and source.startswith('standalone-skills/') and root_path in available):
                    path = root_path
                if path in available:
                    add(path)
                    resolved.append({'from': p, 'to': path})
                elif (source.startswith('standalone-skills/') and p.startswith('skills/' + slug + '/')
                      and re.fullmatch(r'(?:references|scripts|assets)/[\w./-]+\.(?:md|py|js|json|html|txt)', ref)
                      and path not in selected):
                    raise ValueError('Missing portable reference: ' + p + ' -> ' + ref)
    return selected, resolved


def make_guide(slug, info, install_name, version):
    dependency = ('이 ZIP 하나에 작업 지침과 실행 자료가 들어 있습니다. 별도 하네스 설치는 필요하지 않으며, 아래 프로그램이나 연결은 사용하는 기능에 따라 필요합니다.'
                  if not info['runtimeRequired'] else
                  f'Company Agent {version} 소스를 기준으로 작성했습니다. 해당 기능을 제공하는 기존 설치와 활성 세션이 필요합니다. 이 ZIP은 하네스·후크·작업자·MCP 연결을 설치하지 않습니다. 일반 Claude에 ZIP만 복사해도 모든 기능이 동작하는 독립 도구가 아닙니다.')
    guide = f'''# {info['displayName']} — 설치와 사용

{info['desc']}

## 사용 환경
{dependency}
''' + '\n'.join('- ' + r for r in info['requirements']) + f'''
- 포함된 설치 도우미는 Python 3.11 이상과 표준 라이브러리만 사용합니다.

## 먼저 설치 범위 선택
1. ZIP을 별도의 폴더에 압축 해제합니다. 설치기를 실행한다고 자동으로 전역 설치되지 않습니다.
2. **현재 프로젝트** 또는 **내 계정 전역** 중 직접 선택합니다. 전역은 모든 PC 사용자가 아니라 본인 계정입니다.
3. PowerShell에서 실제 업무 폴더로 이동한 뒤 아래 명령에서 압축 해제한 설치기의 경로를 넣습니다.

```powershell
python -X utf8 "압축해제폴더/install_skill.py"
```

프로그램이 설치 범위와 실제 대상 경로를 보여줍니다. 빈 선택은 전역 설치로 처리하지 않으며 q로 취소할 수 있습니다. 프로젝트 위치를 명시하려면 다음처럼 실행합니다.

```powershell
python -X utf8 "압축해제폴더/install_skill.py" --scope project --project-dir "업무폴더의 절대경로"
```

실행 전에 경로만 확인하려면 `--dry-run`을 더합니다. 비대화형 실행은 `--scope project` 또는 `--scope user`와 `--yes`를 모두 직접 지정해야 합니다. 의존성 설치, Claude 설정·모델·MCP·후크 변경은 하지 않습니다.

## 수동 설치도 가능
- 프로젝트 선택: `<업무폴더>/.claude/skills/{install_name}/`를 새로 만들고 ZIP의 모든 파일을 그 안에 복사합니다.
- 내 계정 전역 선택: `~/.claude/skills/{install_name}/`에 복사합니다. `CLAUDE_CONFIG_DIR`를 사용하는 환경은 해당 설정 폴더의 `skills/{install_name}/`를 사용합니다.
- `SKILL.md` 하나만 복사하지 마세요. `source/`의 Python 코드·참고자료·리소스가 함께 있어야 합니다.
- 같은 이름의 설치 폴더가 이미 있으면 덮어쓰지 말고 기존 폴더를 별도 백업한 뒤 새 패키지를 설치합니다. 예전 `square-company-{slug}` 설치가 같은 범위에 있어도 중복 설치하지 않습니다. 기존 개인 수정 내용을 비교해 보관한 뒤 예전 폴더를 스킬 검색 경로 밖으로 옮기고 새 이름으로 설치합니다. 플러그인 캐시와 개인 기억·지식 저장소는 변경하지 않습니다.

## 실행
Claude Code에서 해당 프로젝트를 열고 `/{install_name}`와 함께 할 일을 적습니다. 최상위 SKILL.md에 실행 지침이 들어 있고, 코드와 참고 자료는 `source/skills/{slug}/`에 있습니다. 목록이 갱신되지 않으면 새 대화에서 확인합니다. 다른 호스트는 그 제품의 스킬 설치 위치에 전체 폴더를 두세요. 이 설치기는 Claude Code의 파일 위치만 지원합니다.
등록용 원본 `packageId`와 설치 폴더 이름은 `{slug}`입니다. 다른 스킬이나 하네스를 먼저 설치할 필요는 없습니다.
{('이 항목은 이전 이름 호환용입니다. 신규 사용자는 스킬·도구 제작 도우미(asset-factory)를 우선 사용하세요.' if slug == 'platform-mcp-builder' else '')}

## 새 버전 및 제거
P&T AI SQUARE의 같은 도구에서 새 버전을 등록합니다. 새 원본 `packageId`는 `{slug}`이며 이후에도 이 이름을 유지합니다. 예전에 `company.skills.{slug}`로 등록한 도구도 기존 도구를 선택해 업데이트할 수 있습니다. 이때 플랫폼의 고정 ID는 과거 값으로 남을 수 있고, 새 파일의 원본 ID는 `{slug}`로 표시됩니다. 설치 이름과 실행에는 영향이 없습니다. 플랫폼이 배포 번호를 부여하며 이 ZIP은 자동 업데이트나 플랫폼 접속을 요구하지 않습니다.
제거는 위에서 본인이 선택한 `skills/{install_name}` 폴더만 삭제합니다. 설치 도우미가 추가로 설정한 항목은 없습니다.

## 플랫폼 등록
도구 등록 → 파일 선택에서 이 ZIP 자체를 선택합니다. 이름·설명·프로그램 Claude·유형 Skill·업무 태그·설치 안내·동작 흐름이 배포 정보에서 읽힙니다. 조직·업무 분류와 공개/승인 필요 여부는 등록자가 화면에서 선택합니다. 이 ZIP을 만든 작업은 서버 게시나 실제 PC 설치를 수행하지 않습니다.

설치 위치 참고: https://code.claude.com/docs/en/skills
'''
    if slug == "work-app":
        guide += """
## Windows에서 Work App 설치

이 파일은 스킬 설치용입니다. QUICK에는 이 스킬이 별도로 만든 upload.zip만 올리세요.

- Claude Code 프로젝트는 위 설치기로 설치합니다. PowerShell에서 압축을 해제한 폴더의 install_skill.py에 `--scope project --project-dir "실제 업무 폴더" --yes`를 지정합니다. 경로만 점검하려면 먼저 `--dry-run`을 추가합니다.
- Codex 프로젝트는 수동으로 설치합니다. 업무 폴더 아래 `.agents/skills/work-app/`을 만들고 ZIP 최상위의 모든 파일과 source 폴더를 그대로 복사합니다. 기존 폴더는 덮어쓰지 마세요. Codex에서 `$work-app`으로 호출하고 명령의 `${CLAUDE_SKILL_DIR}`는 실제로 설치한 work-app 폴더의 절대 경로로 바꿉니다.

Codex 경로 안내 https://developers.openai.com/codex/skills/
"""
    return guide
