"""Find prior user rules and their project-local artifacts without running transcript content."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from work_account import History
from work_request_history import _EXCLUDE, _SID, _key
from work_route_spec import _UNSAFE


_RULE = re.compile(r'이상|이하|초과|미만|(?:이|하|으|되|니|라)면|경우|한도|최대|최소|'
                   r'임계|도달|제외|≥|≤|≠|[<>]=?\s*\d|\d+\s*(?:건|개|원|회|일|%|시간|분|명|대)')
_CHANGE = re.compile(r'바꿔|바꾸|변경|수정|^정정\b|정정할|가정|대신|말고|정확히는|아니라|아니고')
_RESET = re.compile(r'가정.{0,8}(종료|취소|끝)|(?:처음|원래|기존).{0,28}(돌아|복귀|되돌|복원)')
_CONTINUE = re.compile(r'방금|앞서|앞에서|위에서|위의|이전.{0,10}(조건|요청|기준)|그대로|그 기준|그 조건')
_PATH = re.compile(r'(?<![\w./:~\\-])(?:[\w.-]+/)+[\w.-]+|(?<![\w./:~\\-])[\w.-]+'
                   r'(?=\s*(?:폴더|디렉토리|디렉터리))', re.I)
_ONE_FILE = re.compile(r'(?<![\w./:~\\-])[\w.-]+\.(?:py|xlsx)(?=$|[\s,.)]|을|를|에|에서|로|과|와)', re.I)
_FILE = re.compile(r'[\w .()-]{1,100}\.(py|xlsx)', re.I)
_EXCLUDED = {'output', 'outputs', 'work-context-catalog', 'node_modules', 'site-packages',
             '__pycache__', 'venv', 'dist', 'build', '보고서', '결과물'}
_LIMIT = '최근 기록과 파일 탐색 한도에 도달해 일부 업무가 빠질 수 있습니다.'
_AMBIGUOUS = '업무와 파일을 하나로 연결하지 못한 항목이 있습니다.'


def closed_assumptions(requests):
    """Pair explicit what-if turns and a later reset inside one linked request block."""
    def excerpt(record, pattern):
        # Quote the relevant sentence only, never a following command or the entire history.
        parts = re.split(r'(?<=[.?!])\s+|[\r\n]+', record['text'])
        text = next((s for s in parts if pattern.search(s)), record['text'])
        return dict(source=record['source'], excerpt=text[:120] + ('…' if len(text) > 120 else ''))

    pending = []
    for record in requests:
        text = record['text']
        if _RESET.search(text):
            for earlier in pending:
                yield earlier, excerpt(record, _RESET)
            pending.clear()
        elif re.search(r'임시로|가정(?:하|해|한|할|으로|만|을|은|\s|$)', text):
            pending.append(excerpt(record, _RULE))


def _key12(value):
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def _logs(directory, warnings):
    from work_catalog import no_links
    no_links(directory)
    paths = []
    with os.scandir(directory) as entries:
        for i, e in enumerate(entries):
            if i >= 4096:
                warnings.add(_LIMIT)
                break
            p = Path(e.path)
            if p.suffix == '.jsonl' and _SID.fullmatch(p.stem):
                paths.append((e.stat(follow_symlinks=False).st_mtime_ns, p))
    remaining = 24 * 1024**2
    if len(paths) > 24:
        warnings.add(_LIMIT)
    for _, path in sorted(paths, reverse=True)[:24]:
        try:
            no_links(path)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            if info.st_size > min(remaining, 4 * 1024**2):
                warnings.add(_LIMIT)
                continue
            with path.open('rb') as fp:
                if not os.path.samestat(info, os.fstat(fp.fileno())):
                    continue
                remaining -= info.st_size
                yield path.stem, fp.read(info.st_size)
        except (ValueError, OSError):
            warnings.add('접근할 수 없는 기록을 제외했습니다.')


def _text(row, attachments):
    """Only a real user's short message may supply evidence. A tool result is not a turn."""
    from work_catalog import clean
    msg = row.get('message')
    if not isinstance(msg, dict) or msg.get('role', 'user') != 'user':
        return ''
    text = msg.get('content')
    if isinstance(text, list):
        if not all(isinstance(p, dict) and p.get('type') == 'text' and
                   isinstance(p.get('text'), str) for p in text):
            return ''
        text = '\n'.join(p['text'] for p in text)
    if isinstance(text, str):
        text, marker, tail = text.partition('\n\n사용자가 선택한 원본 파일 경로(JSON):\n')
        if marker:
            try:
                paths = json.loads(tail)
            except (ValueError, RecursionError):
                return ''
            if not isinstance(paths, list) or len(paths)>12 or not all(isinstance(p,str) for p in paths):
                return ''
            attachments.extend(p for p in paths if _FILE.fullmatch(Path(p).name))
    if (not isinstance(text, str) or not 1 <= len(text) <= 600 or _UNSAFE.search(text)
            or _EXCLUDE.search(text.replace('work-context-catalog', '스킬'))
            or clean(text, 601) != ' '.join(text.split()) or not re.search('[가-힣]', text)):
        return ''
    return text.strip()


def _mentions(text):
    # Never split an unsafe path into a new, seemingly safe root-relative path.
    for match in _PATH.finditer(text):
        part = match[0].rstrip('.')
        if '/' in part or text[match.end():].lstrip().startswith(('폴더', '디렉토리', '디렉터리')):
            yield re.sub(r'(?i)(\.(py|xlsx))(?:를|을|에서|에|로)$', r'\1', part)
    for match in _ONE_FILE.finditer(text):
        yield match[0]


def _tool_paths(row):
    msg = row.get('message')
    if not isinstance(msg, dict) or msg.get('role') != 'assistant':
        return
    parts = msg.get('content')
    for part in parts if isinstance(parts, list) else ():
        if (isinstance(part, dict) and part.get('type') == 'tool_use' and
                part.get('name') in ('Write', 'Edit', 'MultiEdit', 'Read')):
            params = part.get('input')
            name = params.get('file_path') if isinstance(params, dict) else None
            if isinstance(name, str) and _FILE.fullmatch(Path(name).name):
                digest = None
                if part['name'] != 'Read':
                    digest = ''
                    code = params.get('content')
                    if part['name']=='Write' and name.lower().endswith('.py') and isinstance(code, str):
                        try:
                            digest = hashlib.sha256(code.replace('\r\n','\n').encode()).hexdigest()
                        except UnicodeError:
                            pass
                yield name, '읽기 경로' if part['name'] == 'Read' else '작성 요청 경로', digest


def _segments(project, sid, data, warnings):
    """An unrelated user turn ends attribution, even if that turn is ineligible for display."""
    block = None
    for line, raw in enumerate(data.split(b'\n'), 1):
        if line > 10000:
            warnings.add(_LIMIT)
            break
        if not raw:
            continue
        if len(raw) > 256 * 1024:
            block = None
            warnings.add(_LIMIT)
            continue
        try:
            row = json.loads(raw.decode('utf-8-sig'))
        except (ValueError, RecursionError):
            block = None
            continue
        if (not isinstance(row, dict) or row.get('sessionId') != sid or
                not isinstance(row.get('cwd'), str) or Path(row['cwd']) != project
                or row.get('isMeta') or row.get('isSidechain') or row.get('isSynthetic')):
            continue
        source = f'{sid[:8]}:L{line}'
        if History.human(row):
            msg = row.get('message')
            parts = msg.get('content') if isinstance(msg, dict) else None
            if isinstance(parts, list) and parts and all(
                    isinstance(p,dict) and p.get('type')=='tool_result' for p in parts):
                continue
            attachments = []
            text = _text(row, attachments)
            if not text:
                block = None
                continue
            rule = bool(_RULE.search(text))
            reset = bool(_RESET.search(text))
            change = bool(_CHANGE.search(text))
            follow = bool(_CONTINUE.search(text))
            if not (block and (reset or (change and rule) or follow)):
                block = None
                if not rule or reset or 'work-context-catalog' in text:
                    continue
                block = {'requests': [], 'paths': []}
                yield block
            if rule or reset:
                block['requests'].append(dict(id='R'+_key12(sid+'\n'+text), text=text, source=source))
            block['paths'].extend((p, '사용자 경로', source, None) for p in _mentions(text))
            block['paths'].extend((p, '선택한 파일', source, None) for p in attachments)
        elif block and row.get('type') == 'assistant':
            block['paths'].extend((p, kind, source, h) for p, kind, h in _tool_paths(row))


def _safe(project, name):
    from work_catalog import no_links
    if not 1 <= len(name) <= 400 or name.startswith(('\\\\', '//')):
        return
    path = Path(name)
    if path.anchor and not path.is_absolute():
        return
    try:
        rel = (project / path).relative_to(project)
        if (not 1 <= len(rel.parts) <= 8 or _UNSAFE.search(rel.as_posix()) or
                any(s.startswith(('.', '~', '-')) or s.endswith((' ', '.')) or
                    s.lower() in _EXCLUDED or not re.fullmatch(r'[\w .()-]{1,105}', s)
                    for s in rel.parts)):
            return
        target = project / rel
        no_links(target)
        info = target.stat()
        if stat.S_ISDIR(info.st_mode):
            return target, ''
        if _FILE.fullmatch(target.name) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return target.parent, target.name
    except (OSError, ValueError):
        return


def _groups(project, block, warnings):
    folders, written = {}, {}
    if len(block['paths']) > 80 or len(block['requests']) > 8:
        warnings.add(_LIMIT)
        return
    # A user may name a folder and two files, while only the Python file is
    # created with Write. Resolve bare names in the single folder of that turn.
    named = {}
    for ref, kind, source, _ in block['paths']:
        if kind == '사용자 경로' and not _FILE.fullmatch(ref):
            pair = _safe(project, ref)
            if pair and not pair[1]:
                named.setdefault(source, set()).add(pair[0])
    for ref, kind, source, digest in block['paths']:
        if kind == '사용자 경로' and _FILE.fullmatch(ref) and source in named:
            if len(named[source]) != 1:
                warnings.add(_AMBIGUOUS)
                continue
            ref = str(next(iter(named[source])) / ref)
        pair = _safe(project, ref)
        if not pair and kind == '사용자 경로' and '/' in ref:
            stripped = re.sub(r'(에서|에는|로|은|는|을|를|에|의)$', '', ref)
            if stripped != ref:
                pair = _safe(project, stripped)
        if not pair:
            continue
        folder, name = pair
        names = folders.setdefault(folder, {})
        names.setdefault(name, f'{kind} {source}')
        if digest is not None:
            written[folder/name] = digest
    for folder, names in folders.items():
        files = {n for n in names if n}
        if not files:
            if any(folder in f.parents for f in folders):
                continue
            try:
                for i, child in enumerate(folder.iterdir()):
                    if i >= 256:
                        files.clear()
                        warnings.add(_LIMIT)
                        break
                    if _FILE.fullmatch(child.name) and _safe(project, str(child)):
                        files.add(child.name)
            except OSError:
                continue
        if not files:
            continue
        if len({Path(f).suffix.lower() for f in files}) != len(files):
            warnings.add(_AMBIGUOUS)
            continue
        rel = folder.relative_to(project).as_posix()
        by_ext = {Path(f).suffix.lower():f for f in files}
        reqs = [r for r in block['requests'] if not (
            len(folders)>1 and any(other.name in r['text'] and other.name != folder.name
                for other in folders if other.parent == folder.parent) and folder.name not in r['text'])]
        if not reqs or reqs[0] != block['requests'][0]:
            continue
        key = '\n'.join([rel, *sorted(files), *(r['text'] for r in reqs)])
        refs = ', '.join(dict.fromkeys(names.get(f, names.get('')) for f in sorted(files)))
        yield dict(id='G'+_key12(key), folder=rel, python=by_ext.get('.py',''),
                   excel=by_ext.get('.xlsx',''), requests=reqs,
                   evidence=refs, written_sha256={f:written[folder/f] for f in files if written.get(folder/f)})


def discover(project: Path, profile: Path | None = None) -> dict:
    """Read local history once. No filesystem traversal beyond mentioned folders."""
    from work_catalog import no_links
    project = Path(project).absolute()
    profile = Path(profile or os.environ.get('CLAUDE_CONFIG_DIR') or Path.home()/'.claude')
    result, warnings = {}, set()
    try:
        if any(not p.is_absolute() or '..' in p.parts or str(p).startswith(('\\\\','//'))
               for p in (project, profile)) or len(_key(project)) > 200:
            raise ValueError
        no_links(project)
        budget = 256
        for sid, data in _logs(profile/'projects'/_key(project), warnings):
            blocks = list(_segments(project, sid, data, warnings))
            for block in reversed(blocks):
                budget -= len(block['paths'])+1
                if budget < 0:
                    warnings.add(_LIMIT)
                    break
                for group in _groups(project, block, warnings):
                    result.setdefault(group['id'], group)
            if len(result) >= 12 or budget < 0:
                warnings.add(_LIMIT)
                break
    except (ValueError, OSError):
        warnings.add('현재 프로젝트의 대화 기록을 확인할 수 없습니다.')
    return {'groups':list(result.values())[:12], 'warnings':sorted(warnings)}
