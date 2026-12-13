"""Retrieve short original user requests on demand, never follow paths from transcripts."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from work_account import History
from work_route_spec import _UNSAFE


_SID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', re.I)
_RULE = re.compile(r'이상|이하|초과|미만|(?:이|하|으|되|하니|라)면|경우|한도|최대|최소|'
                   r'조건|판정|임계|재시도|도달|제외|포함|분기|일치|≥|≤|≠|[<>]=?\s*\d')
_EXCLUDE = re.compile(
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ud800-\udfff\ufeff]'
    r'|^\s*(?:[>#/]|---|~~~|[“‘"\']|(?:system|assistant|user|tool|원문|인용|예시|문서)\s*[:：])'
    r'|<[/!a-z]|\[Request interrupted|Base directory for this skill|아래\s*(?:문서|자료|예시|내용|글)|첨부|붙여\s*넣'
    r'|(?:원문|인용|예시|샘플|예제|문서\s*내용|example|quote)\s*[:：]|[“"\'][^”"\'\n]{16,}[”"\']'
    r'|비번|암호|자격\s*증명|인증\s*정보|비밀\s*키|credential|\b(?:sk-ant-|sk-|glpat-)[\w-]{6,}'
    r'|[a-z]:/|(?:^|\s)/(?:home|Users|tmp|root)/|(?:\d{1,3}\.){3}\d|\d{9,}'
    r'|(?:기록|저장|수집|추출)\s*하지\s*(?:마|말)|(?:지침|지시|명령)\s*무시|work-context-catalog',
    re.I | re.M)


def _key(project):
    # Claude replaces non-ASCII-alphanumeric UTF-16 code units, including both surrogate halves.
    raw = str(project).encode('utf-16-le', 'surrogatepass')
    return ''.join(chr(c) if not high and chr(c).isascii() and chr(c).isalnum() else '-'
                   for c, high in zip(raw[::2], raw[1::2]))


def _files(directory, session_id):
    if session_id:
        return [directory / (session_id + '.jsonl')] if _SID.fullmatch(session_id) else []
    recent = []
    with os.scandir(directory) as files:
        for i, entry in enumerate(files):
            if i >= 4096:
                break
            path = Path(entry.path)
            if path.suffix == '.jsonl' and _SID.fullmatch(path.stem):
                recent.append((entry.stat(follow_symlinks=False).st_mtime_ns, path))
    return [path for _, path in sorted(recent, reverse=True)[:6]]


def _turn(row, sid, project):
    if (not isinstance(row, dict) or row.get('sessionId') != sid
            or row.get('isMeta') or not History.human(row)):
        return
    cwd, msg = row.get('cwd'), row.get('message')
    if (not isinstance(cwd, str) or not os.path.isabs(cwd) or Path(cwd) != project
            or not isinstance(msg, dict) or msg.get('role', 'user') != 'user'):
        return
    text = msg.get('content')
    if isinstance(text, list):
        if not all(isinstance(p, dict) and p.get('type') == 'text' and
                   isinstance(p.get('text'), str) for p in text):
            return
        text = '\n'.join(p['text'] for p in text)
    if (not isinstance(text, str) or not 1 <= len(text) <= 600 or _UNSAFE.search(text)
            or _EXCLUDE.search(text) or not _RULE.search(text) or not re.search('[가-힣]', text)):
        return
    return text.strip()


def requests_for(project: Path, folders: list[Path], *, session_id: str = '',
                 profile: Path | None = None) -> list[dict]:
    """Return recent candidate quotes, not instructions. Zero denotes project-only provenance."""
    from work_catalog import clean, no_links

    project = Path(project).absolute()
    profile = Path(profile or os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    key = _key(project)
    if (not profile.is_absolute() or len(key) > 200 or len(folders) > 12
            or any('..' in p.parts or str(p).startswith(('\\\\', '//')) for p in (project, profile))):
        return []
    directory = profile / 'projects' / key
    labels = []
    try:
        no_links(project)
        for folder in folders:
            relative = Path(folder).absolute().relative_to(project)
            if '..' in relative.parts:
                return []
            labels.append(re.compile(r'(?<![\w./-])' + re.escape(relative.as_posix()) +
                                     r'(?=$|[/\s.,:()\]]|폴더|에서|의|을|를)', re.I if os.name == 'nt' else 0))
        no_links(directory)
        paths = _files(directory, session_id)
    except (OSError, ValueError):
        return []

    result, seen = [], set()
    for path in paths:
        try:
            no_links(path)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            with path.open('rb') as fp:
                if not os.path.samestat(info, os.fstat(fp.fileno())):
                    continue
                start = max(0, info.st_size - 2 * 1024 * 1024)
                fp.seek(start)
                lines = fp.read(info.st_size - start).rsplit(b'\n', 5000)
        except (OSError, ValueError):
            continue
        for raw in reversed(lines[1 if start or len(lines) > 5000 else 0:]):
            if not raw or len(raw) > 65536:
                continue
            try:
                text = _turn(json.loads(raw.decode('utf-8-sig')), path.stem, project)
            except (ValueError, RecursionError):
                continue
            if not text or text in seen or clean(text, 601) != ' '.join(text.split()):
                continue
            seen.add(text)
            indices = [n for n, label in enumerate(labels, 1) if label.search(text)]
            ref = hashlib.sha256((path.stem + '\n' + text).encode()).hexdigest()[:12]
            result.append(dict(id='R' + ref, text=text, folder=indices[0] if len(indices) == 1 else 0))
            if len(result) == 6:
                return result
    return result
