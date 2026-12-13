"""Bounded, scoped evidence from native conversation records for local analysis."""
from __future__ import annotations

from collections import Counter
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat

from work_execution import NAME, describe, result_state, tool_records
from work_process import request_steps

MAX_WORKFLOWS = 40
MAX_EPISODES = 96
MAX_SOURCES = 38
MAX_BUFFERED_SOURCES = 92
MAX_CALLS = 400
MAX_TEXT = 1800
MAX_ARTIFACT_BYTES = 96 * 1024
_SENSITIVE = re.compile(r'(?i)credential|secret|token|password|passwd|authorization|api[_ -]?key|private[_-]?key|^\.env')
_IDENTIFIER = re.compile(r'[A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*){0,3}', re.ASCII)
_SKILL = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}(?::[a-zA-Z0-9][a-zA-Z0-9_-]{0,63})?')
_FOLLOWUP = re.compile(r'^\s*(?:위\s*(?:결과|작업|자료|내용|보고서)|그\s*(?:결과|작업|자료|내용|보고서|다음)|이어서|같은\s*(?:작업|보고서|범위)|(?:이|이번)\s*(?:작업|분석|보고서|결과)(?:는|를|을|에)\b|(?:continue|revise|update)\s+(?:that|the above|the same)\b)', re.I)
_SUMMARY_KEYS = {
    'table': '테이블', 'tables': '테이블', 'dataset': '데이터셋', 'datasets': '데이터셋',
    'table_name': '테이블', 'table_names': '테이블', 'result_columns': '필요 데이터',
    'column_names': '필요 데이터', 'columnNames': '필요 데이터', 'columnCount': '반환 열 수',
    'database': '데이터베이스', 'schema_name': '스키마', 'schema': '스키마',
    'columns': '필요 데이터', 'column': '필요 데이터', 'fields': '필요 데이터',
    'required_fields': '필요 데이터', 'group_by': '집계 기준', 'sort_by': '정렬 기준',
    'where': '조회 조건', 'filter': '조회 조건', 'filters': '조회 조건',
    'row_count': '반환 행 수', 'total_rows': '반환 행 수', 'record_count': '반환 행 수',
    'rowCount': '반환 행 수', 'rowsReturned': '반환 행 수',
    'status': '반환 상태', 'start_date': '조회 시작일', 'end_date': '조회 종료일',
    'limit': '조회 상한', 'report_type': '산출물 형식', 'output_format': '산출물 형식',
    'constraint': '제약 조건', 'constraints': '제약 조건', 'exceptions': '예외 조건',
}
_FILE_TOOLS = {'read': 'input', 'read_file': 'input', 'write': 'output', 'write_file': 'output',
               'edit': 'output', 'multiedit': 'output'}
_EMAIL = re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.I | re.ASCII)
_LOCATION = re.compile(r'(?i)(?:\b(?:file|ssh|ftp|smb|jdbc):[^\s<>"\)]+|\\\\[^\s<>"\)]+|'
                       r'(?<![\w/])/(?:mnt|var|tmp|etc|opt|srv|private|workspace|workspaces|Volumes|root)/[^\s<>"\)]+)')
_SKIP_DIRS = {'.git', '.svn', 'node_modules', '__pycache__', '.venv', 'venv', 'build', 'dist',
               '.cache', 'cache', 'tool-results', 'logs', 'screenshots', 'images'}


def _hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _safe_excerpt(value, clean, limit=MAX_TEXT):
    if not isinstance(value, str):
        return ''
    value = re.sub(r'-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|$)',
                   '[개인키 가림]', value[:MAX_ARTIFACT_BYTES])
    value = re.sub(r'<(system-reminder|environment_context|local-command-stdout|tool_result)\b[^>]*>[\s\S]*?</\1>', '', value, flags=re.I)
    value = re.sub(r'```[\s\S]*?(?:```|$)', '', value)
    value = re.sub(r'<!--(?:[\s\S]*?-->|[\s\S]*$)', '', value)
    lines, remaining = [], limit
    for raw in value.splitlines()[:115]:
        raw = re.sub(r'^\s*\d+\t', '', raw)
        if _SENSITIVE.search(raw.partition(':')[0]) and ':' in raw:
            continue
        raw = _EMAIL.sub('[메일 가림]', raw)
        raw = _LOCATION.sub('[경로 가림]', raw)
        raw = re.sub(r'(?<!\d)(?:\+82[- .]?(?:0)?|0)1[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)', '[전화번호 가림]', raw)
        raw = re.sub(r'(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)', '[식별번호 가림]', raw)
        safe = clean(raw, min(480, remaining))
        if safe:
            lines.append(safe)
            remaining -= len(safe) + 1
        if remaining <= 0:
            break
    return '\n'.join(lines)[:limit]


def _arguments(value):
    if isinstance(value, str) and len(value) <= MAX_ARTIFACT_BYTES:
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def _patch_target(value):
    if not isinstance(value, str) or len(value) > MAX_ARTIFACT_BYTES:
        return '', '', False
    marker = re.findall(r'^\*\*\* (Add|Update|Delete|Move to)\s*(?: File)?\s*:\s*([^\r\n]+)', value, re.M)
    if len(marker) != 1 or marker[0][0] not in ('Add', 'Update'):
        return '', '', False
    action, path = marker[0]
    added = '\n'.join(line[1:] for line in value.splitlines() if line.startswith('+'))
    return path.strip(), added, action == 'Update'


def _texts(value):
    """Only textual envelopes, ignoring images, attachments and arbitrary objects."""
    if isinstance(value, str):
        return value[:MAX_ARTIFACT_BYTES]
    if isinstance(value, list):
        return '\n'.join(item['text'][:MAX_ARTIFACT_BYTES // 8] for item in value[:8]
                         if isinstance(item, dict) and item.get('type') in ('text', 'output_text')
                         and isinstance(item.get('text'), str))
    return ''


def _structured_values(value, clean, allow_list=True):
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return _safe_excerpt(str(value), clean, 130)
    if allow_list and isinstance(value, list):
        return ', '.join(text for row in value[:20] if (text := _structured_values(row, clean, False)))[:350]
    if isinstance(value, dict):
        # Keep field names and explicit operators but never arbitrary filter literals.
        return ', '.join(key for key in list(value)[:20] if isinstance(key, str)
                         and _IDENTIFIER.fullmatch(key) and not _SENSITIVE.search(key))[:350]
    return ''


def _fields(value, scalar_keys):
    if isinstance(value, dict):
        value = list(value.get('properties', value))[:25] if isinstance(value.get('properties', value), dict) else []
    if isinstance(value, str):
        value = value.split(',')[:25]
    if not isinstance(value, list):
        return ''
    names = []
    for field in value[:25]:
        if isinstance(field, dict):
            field = next((field[key] for key in scalar_keys if isinstance(field.get(key), str)), None)
        if not isinstance(field, str):
            continue
        field = field.strip()
        if len(field) <= 80 and re.fullmatch(r'[가-힣A-Za-z0-9_. $-]+', field) and not _SENSITIVE.search(field):
            names.append(field)
    return ', '.join(dict.fromkeys(names))[:350]


def _sql_summary(value):
    if not isinstance(value, str) or len(value) > MAX_ARTIFACT_BYTES:
        return []
    scrubbed = re.sub(r"'(?:''|[^'])*'|--[^\r\n]*|/\*[\s\S]*?\*/", ' ', value)
    select = re.search(r'\bselect\s+(.+?)\bfrom\b', scrubbed, re.I | re.S)
    if not select:
        return []
    tables = re.findall(r'(?i)\b(?:from|join)\s+([A-Z_][\w$.]*)\b', scrubbed)
    fields = []
    for expression in select.group(1).split(',')[:25]:
        field = re.split(r'\s+', expression.strip(), maxsplit=1)[0].strip('"`[]')
        if _IDENTIFIER.fullmatch(field):
            fields.append(field)
    where = re.search(r'(?is)\bwhere\b(.*?)(?:\bgroup\s+by\b|\border\s+by\b|\blimit\b|$)', scrubbed)
    condition = re.findall(r'(?i)\b([A-Z_][\w$.]*)\s*(?:[<>=]|\b(?:in|between|like|is)\b)', where.group(1)) if where else []
    labels = [('테이블', tables), ('필요 데이터', fields), ('조회 조건 필드', condition)]
    return [name + ': ' + ', '.join(list(dict.fromkeys(values))[:20]) for name, values in labels if values]


def _tool_metadata(payload, clean, *, output=False, connected=False):
    info = _arguments(payload)
    if not info and output:
        raw = _texts(payload)
        info = _arguments(raw)
        if not info:
            # Structured labels only. Skip free-form outputs and returned rows.
            labels = r'필요 데이터|컬럼|테이블|조회 조건|조회 결과 요약|반환 행 수|제약 조건|예외 조건|산출물(?: 형식)?|검증 결과|[Cc]olumns|[Tt]ables|[Ff]ilters|[Rr]ow count'
            return _safe_excerpt('\n'.join(line for line in raw.splitlines()[:40]
                if re.match(r'^(?:[-*]\s+)?(?:' + labels + r')\s*[:=]', line.strip())), clean, 620)
    if output and isinstance(info.get('structuredContent'), dict):
        info = info['structuredContent']
    if output and not (_SUMMARY_KEYS.keys() & info.keys()):
        for key in ('data', 'result', 'metadata'):
            if isinstance(info.get(key), dict) and _SUMMARY_KEYS.keys() & info[key].keys():
                info = info[key]
                break
    lines = []
    for key, label in _SUMMARY_KEYS.items():
        if key not in info:
            continue
        raw_value = info[key]
        if label == '필요 데이터':
            value = _fields(raw_value, ('name', 'field', 'column', 'column_name', 'columnName'))
        elif label in ('테이블', '데이터셋'):
            value = _fields(raw_value, ('name', 'table_name', 'table', 'dataset'))
        elif key == 'schema' and isinstance(raw_value, dict):
            columns = next((raw_value[child] for child in ('fields', 'columns') if child in raw_value), raw_value.get('properties'))
            value = _fields(columns, ('name', 'column_name', 'column'))
            label = '필요 데이터'
        else:
            value = _structured_values(raw_value, clean)
        if value:
            lines.append(label + ': ' + value)
    if not output:
        for key in ('sql', 'query'):
            lines.extend(_sql_summary(info.get(key)))
        if connected:
            # These names describe the recorded tool interface alone. Their
            # arbitrary input values are intentionally omitted.
            generic = [key for key in list(info)[:40] if isinstance(key, str)
                       and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,47}', key)
                       and key not in _SUMMARY_KEYS and not _SENSITIVE.search(key)
                       and key.casefold() not in ('headers', 'env', 'config', 'command', 'credentials')]
            if generic:
                lines.append('MCP 입력 이름: ' + ', '.join(generic[:12]))
    return _safe_excerpt('\n'.join(dict.fromkeys(lines)), clean, 740)


def _named_path(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or re.search(r'[\x00-\x1f<>|*?]', value) or value.startswith(('\\\\', '//', '~'))):
        return None
    path = Path(value)
    if path.drive and not path.is_absolute():
        return None
    names = [name for name in path.parts if name != path.anchor]
    if any(name == '..' or ':' in name or name.lower() in _SKIP_DIRS or _SENSITIVE.search(name) for name in names):
        return None
    if any(left.lower() == 'work-context-catalog' and right.lower() in ('outputs', '.work')
           for left, right in zip(names, names[1:])):
        return None
    return path


def _within(path, root):
    try:
        return os.path.commonpath([os.path.normcase(str(path)), os.path.normcase(str(root))]) == os.path.normcase(str(root))
    except ValueError:
        return False


def _safe_location(path, no_links):
    """A historical path may have vanished; its nearest existing ancestor must be local."""
    try:
        for candidate in (path, *path.parents):
            try:
                no_links(candidate)
            except FileNotFoundError:
                continue
            return True
    except (OSError, ValueError):
        return False
    return False


def _case_bytes(folder, name, budget):
    """Read only fixed local inputs. Reject links, replacements and oversized files."""
    path = folder / name
    try:
        for parent in path.parents:
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError(f'{name}의 상위 폴더에 연결 경로가 있습니다.')
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ValueError(f'{name}은 연결되지 않은 일반 파일이어야 합니다.')
        if info.st_size > budget:
            raise ValueError(f'{name}이 {budget:,}바이트 한도를 초과했습니다.')
        with path.open('rb') as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError(f'{name}이 확인 중 교체됐습니다.')
            data = stream.read(budget + 1)
            if len(data) != info.st_size or info.st_mtime_ns != os.fstat(stream.fileno()).st_mtime_ns:
                raise ValueError(f'{name}이 읽는 중 변경됐습니다.')
        return data
    except OSError:
        raise ValueError(f'{name}이 없거나 읽을 수 없습니다.') from None


def _case_text(folder, name, budget):
    try:
        return _case_bytes(folder, name, budget).decode('utf-8-sig')
    except UnicodeError:
        raise ValueError(f'{name}을 UTF-8로 저장하세요.') from None


def _case_rows(folder, name, header, limit):
    text = _case_text(folder, name, 8 * 1024 * 1024)
    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    try:
        if next(reader, None) != header:
            raise ValueError(f'{name} 열은 {",".join(header)} 순서여야 합니다.')
        for i, row in enumerate(reader, 1):
            if i > limit:
                raise ValueError(f'{name}이 {limit:,}행 한도를 초과했습니다.')
            if len(row) != len(header) or not re.fullmatch(r'[\w.-]{1,80}', row[0]):
                raise ValueError(f'{name} {reader.line_num}행의 열 수나 id를 확인하세요.')
            yield reader.line_num, row
    except csv.Error:
        raise ValueError(f'{name} {reader.line_num}행의 CSV 형식을 확인하세요.') from None


def inspect_case(folder: Path) -> dict:
    """Check per-ID trace transitions. Never execute the conditions or infer their truth."""
    from work_route_spec import parse_spec, fingerprint

    folder = Path(folder).absolute()
    if '..' in folder.parts or str(folder).startswith(('\\\\', '//')) or not folder.name:
        raise ValueError('연결 경로나 상위 경로 없이 업무 폴더를 선택하세요.')
    spec = _case_text(folder, '업무서.md', 128 * 1024)
    flow = parse_spec(spec)
    titles = re.findall(r'^# ([^\r\n]+)', spec, re.M)
    if len(titles) != 1 or not 1 <= len(titles[0].strip()) <= 120:
        raise ValueError('업무서.md에 #으로 시작하는 업무 제목을 한 줄로 적으세요.')

    # A step with no decision falls through. Resolve the next gate once per step.
    gates, targets = {}, {'END': 'END', 'HOLD': 'HOLD'}
    routes = {}
    for decision in flow['decisions']:
        key, parent = decision['id'], decision['predecessor']
        if parent.startswith('S'):
            gates[parent] = key
        targets[key] = key
        for path in decision['paths']:
            routes[key, path['label']] = path
    following = 'END'
    for step in reversed(flow['steps']):
        following = targets[step['id']] = gates.get(step['id'], following)

    counts, hits, outcomes, progress = Counter(), Counter(), {}, {}
    fields = ['id', 'group', 'status', 'rounds', 'value']
    for line, (item, group, status, rounds, value) in _case_rows(folder, 'result.csv', fields, 50000):
        if item in outcomes:
            raise ValueError(f'result.csv {line}행의 id가 중복됐습니다.')
        if (not re.fullmatch(r'[\w .()/-]{1,80}', group) or not group.strip()
                or not re.fullmatch(r'[\w가-힣][\w ()-]{0,31}', status) or status != status.strip()
                or _SENSITIVE.search(status) or not re.fullmatch('[0-9]{1,6}', rounds)
                or (value and not re.fullmatch(r'-?[0-9]{1,24}(?:\.[0-9]{1,16})?', value))):
            raise ValueError(f'result.csv {line}행의 그룹, 상태, 회차 또는 수치가 올바르지 않습니다.')
        counts[status] += 1
        if len(counts) > 32:
            raise ValueError('result.csv의 상태 종류가 32개를 초과했습니다.')
        outcomes[item] = (line, int(rounds))
    if not outcomes:
        raise ValueError('result.csv에 비교할 결과가 없습니다.')

    trace_fields = ['id', 'decision', 'round', 'answer']
    for line, (item, key, turn, answer) in _case_rows(folder, 'trace.csv', trace_fields, 200000):
        if item not in outcomes:
            raise ValueError(f'trace.csv {line}행에 결과에 없는 id가 있습니다.')
        expected, current = progress.get(item, (targets['S1'], 0))
        if expected in ('END', 'HOLD'):
            raise ValueError(f'trace.csv {line}행에 종료 후 추가 판단이 있습니다.')
        if key != expected or (key, answer) not in routes:
            raise ValueError(f'trace.csv {line}행에서 {expected} 판단과 참 또는 거짓 응답을 확인하세요.')
        if not re.fullmatch('[0-9]{1,6}', turn) or int(turn) != current:
            raise ValueError(f'trace.csv {line}행의 예상 회차는 {current}입니다.')
        hits[key, answer] += 1
        route = routes[key, answer]
        progress[item] = (targets[route['target']], current + int(route['kind'] in ('repeat', 'retry')))

    retries = 0
    for item, (line, rounds) in outcomes.items():
        if item not in progress or progress[item][0] not in ('END', 'HOLD'):
            raise ValueError(f'result.csv {line}행의 판단 기록이 없거나 종료되지 않았습니다.')
        if progress[item][1] != rounds:
            raise ValueError(f'result.csv {line}행의 재처리 횟수가 판단 기록과 다릅니다.')
        retries += rounds

    for decision in flow['decisions']:
        for path in decision['paths']:
            count = hits[decision['id'], path['label']]
            path['label'] += f' ({count:,}회)'
    rows, evaluations = len(outcomes), sum(hits.values())
    summary = f'결과 {rows:,}건, 판단 {evaluations:,}회, 재처리 {retries:,}회'
    statuses = ', '.join(f'{k} {n:,}건' for k, n in counts.most_common())
    flow['knowledge'].append(dict(label='실제 응답', basis='판정 기록', decision='',
                                  refs=['result.csv', 'trace.csv'], text=f'{summary}. {statuses}.'))
    return dict(id=folder.name, title=titles[0].strip(), summary=summary, flow=flow, fingerprint=fingerprint(spec),
                rows=rows, decisions=evaluations, retries=retries, counts=dict(counts))


class EvidenceStore:
    def __init__(self, clean, no_links):
        self.clean, self.no_links = clean, no_links
        self.roots, self.skill_roots = [], []
        self.episodes = {}
        self.coverage = Counter()
        self.directory_checks = {}

    def register(self, root, alias, scope, sessions_only):
        if not sessions_only and scope != 'profile':
            self.roots.append((root, alias))
        if scope == 'profile' and root.name.lower() == 'projects':
            skills = root.parent / 'skills'
            self.skill_roots.append((skills, alias + '-skills'))
        elif scope == 'profile' and not sessions_only and root.name.lower() == '.claude':
            self.skill_roots.append((root / 'skills', alias + '-skills'))

    def session(self, in_scope=False):
        return SessionEvidence(self, in_scope)

    def allowed_directory(self, cwd):
        path = _named_path(cwd)
        if not path or not path.is_absolute():
            return False
        key = os.path.normcase(str(path))
        if key not in self.directory_checks:
            if len(self.directory_checks) >= 1024:
                self.directory_checks.clear()
            self.directory_checks[key] = _safe_location(path, self.no_links)
        return self.directory_checks[key]

    def finish(self, trace, key, partial):
        if not trace.scope_seen:
            return
        self.coverage['scanned_sessions'] += 1
        for episode in trace.episodes:
            sources, calls = episode['sources'], episode['calls']
            if not calls and not any(s['kind'] == 'assistant' for s in sources):
                continue
            if episode['ambiguous']:
                episode['gaps'].add('한 요청에서 여러 업무를 지시하여 호출을 특정 업무에 연결하지 못했습니다.')
            if trace.partial or partial:
                episode['gaps'].add('이 세션의 일부 기록이 누락되었거나 분석 범위를 넘었습니다.')
            score = int(bool(calls)) + sum(call['status'] == 'returned' for call in calls.values())
            score += 4 * sum(bool(call['artifact'] or call['skill']) for call in calls.values())
            episode_id = _hash(key + ':' + episode['key'])[:24]
            hit = self.episodes.get(episode_id)
            if hit and hit[0] >= score:
                continue
            insert = (score, key, episode)
            if not hit and len(self.episodes) >= MAX_WORKFLOWS:
                weakest = min(self.episodes, key=lambda ident: (self.episodes[ident][0], ident))
                self.coverage['omitted_workflows'] += 1
                if (score, episode_id) <= (self.episodes[weakest][0], weakest):
                    continue
                del self.episodes[weakest]
            self.episodes[episode_id] = insert

    def _authorized(self, raw, cwd, skill=False):
        path = _named_path(raw)
        if not path:
            return None
        if not path.is_absolute():
            base = _named_path(cwd) if cwd else None
            if not base or not base.is_absolute():
                return None
            path = base / path
        allowed = self.roots + self.skill_roots if skill else self.roots
        matches = sorted(((root, alias) for root, alias in allowed if _within(path, root)),
                         key=lambda entry: len(entry[0].parts), reverse=True)
        if not matches:
            return None
        # A recorded snapshot remains useful for a removed file, but never resolve
        # through a symlink, reparse point or unapproved parent.
        if not _safe_location(path, self.no_links):
            return None
        root, alias = matches[0]
        try:
            relative = path.relative_to(root)
        except ValueError:
            return None
        if not relative.parts or _named_path(relative.as_posix()) is None:
            return None
        return path, self.clean(alias + '/' + relative.as_posix(), 260)

    def _read(self, path):
        try:
            self.no_links(path)
            if not stat.S_ISREG(path.stat().st_mode):
                return '', False
            with path.open('rb') as stream:
                raw = stream.read(MAX_ARTIFACT_BYTES + 1)
            partial = len(raw) > MAX_ARTIFACT_BYTES
            return raw[:MAX_ARTIFACT_BYTES].decode('utf-8-sig', errors='replace'), partial
        except (OSError, ValueError):
            return '', False

    def _skill_file(self, call):
        pinned = call.get('skill_path')
        if pinned:
            return self._authorized(pinned, call['cwd'], skill=True)
        skill = call['skill']
        if ':' in skill:
            return None  # Plugin identity alone cannot establish its origin/version.
        paths = set()
        cwd = _named_path(call['cwd'])
        for root, _ in self.roots:
            if cwd and _within(cwd, root):
                for folder in (cwd, *cwd.parents):
                    if not _within(folder, root):
                        break
                    paths.add(folder / '.claude' / 'skills' / skill / 'SKILL.md')
            if root.name.lower() == 'skills':
                paths.add(root / skill / 'SKILL.md')
        for root, _ in self.skill_roots:
            paths.add(root / skill / 'SKILL.md')
        matches = []
        for path in paths:
            hit = self._authorized(str(path), call['cwd'], skill=True)
            if hit and path.is_file():
                matches.append(hit)
        return matches[0] if len(matches) == 1 else None

    def _artifact(self, call, gaps, coverage):
        skill = bool(call['skill'])
        if call['status'] == 'error':
            return None
        if call['status'] != 'returned':
            gaps.add('결과가 없는 파일 또는 Skill 호출은 사용과 생성의 근거로 채택하지 않았습니다.')
            coverage['unresolved_artifacts'] += 1
            return None
        linked = self._skill_file(call) if skill else self._authorized(call['artifact'], call['cwd'],
            skill=call['artifact'].replace('\\', '/').lower().split('/')[-1] == 'skill.md')
        if not linked:
            gaps.add('파일 또는 Skill의 정확한 위치를 확인하지 못했거나 지정 범위 밖입니다.')
            coverage['unresolved_artifacts'] += 1
            if skill:
                return 'skill', 'guide', 'unconfirmed', '호출과 응답 확인 / 당시 정의 미확인', call['skill'], ''
            return None
        path, label = linked
        kind = 'skill' if path.name.lower() == 'skill.md' or skill else 'markdown'
        role = 'guide' if kind == 'skill' and call['role'] != 'output' else call['role']
        if call['snapshot']:
            body, partial = call['snapshot'], call['snapshot_partial']
            detail = '편집 구간 기록' if call['edit'] else '실행 시점 기록'
            status = 'observed'
        else:
            body, partial = self._read(path)
            detail = '현재 파일 (당시 버전 미확인)'
            status = 'reference' if body else 'unconfirmed'
        if partial:
            detail += ' / 일부'
        if kind == 'skill':
            use = '호출된 Skill' if skill else '작성하거나 수정한 Skill 정의' if role == 'output' else '읽은 Skill 정의'
            detail = use + ' / ' + detail
        if not body:
            gaps.add('연결한 파일의 본문이 기록에 남아 있지 않거나 읽을 수 없습니다.')
            coverage['unresolved_artifacts'] += 1
        return kind, role, status, detail, label, _safe_excerpt(body, self.clean)

    def bundle(self):
        workflows = []
        counts = self.coverage.copy()
        for episode_id, (_, session_key, episode) in sorted(self.episodes.items(), key=lambda pair: (-pair[1][0], pair[0])):
            gaps = set(episode['gaps'])
            artifacts = []
            call_artifacts = sorted((call for call in episode['calls'].values() if call['artifact'] or call['skill']),
                                    key=lambda call: (call['role'] == 'output', bool(call['skill']), call['line']), reverse=True)
            for call in call_artifacts[:12]:
                artifact = self._artifact(call, gaps, counts)
                if artifact:
                    kind, role, status, detail, label, body = artifact
                    artifacts.append({'kind': kind, 'role': role, 'status': status, 'label': label, 'text': body,
                                    'line': call.get('snapshot_line', call['line']), 'detail': detail, 'tool': call['name']})
            if len(call_artifacts) > 12:
                gaps.add('추가 파일 근거가 수집 한도를 넘었습니다.')
            available = MAX_SOURCES - len(artifacts)
            timeline = sorted(episode['sources'], key=_source_priority, reverse=True)
            if len(timeline) > available:
                gaps.add('업무 근거의 표시 상한을 넘어 주요 근거를 우선 표시했습니다.')
            sources = [*timeline[:available], *artifacts]
            finalized = []
            document_keys = set()
            for seq, item in enumerate(sorted(sources, key=lambda data: data['line']), 1):
                if item['kind'] in ('skill', 'markdown'):
                    doc_key = item['kind'], item['role'], item['label'], item['text']
                    if doc_key in document_keys:
                        continue
                    document_keys.add(doc_key)
                source = {k: v for k, v in item.items() if k not in ('line', 'detail', 'priority')}
                if item['kind'] in ('request', 'assistant'):
                    source['label'] = '사용자 지시와 수정' if item['kind'] == 'request' else 'Claude/Codex 응답'
                source['id'] = _hash(episode_id + ':' + str(item['line']) + ':' + str(seq))[:20]
                source['locator'] = f'세션 {session_key[:12]} / JSONL {item["line"]}행'
                if item.get('detail'):
                    source['locator'] += ' / ' + item['detail']
                finalized.append(source)
            workflows.append({'id': episode_id, 'title': episode['title'], 'sources': finalized,
                              'gaps': sorted(gaps)})
        coverage = dict(counts, workflows=len(workflows),
            partial_workflows=sum(bool(workflow['gaps']) for workflow in workflows))
        for key, kind in (('linked_document_sources', 'markdown'), ('linked_skill_sources', 'skill'),
                          ('tool_results', 'tool_result')):
            coverage[key] = sum(source['kind'] == kind for workflow in workflows for source in workflow['sources'])
            if kind == 'skill':
                coverage[key] -= sum(source['kind'] == kind and source['status'] == 'unconfirmed'
                                     for workflow in workflows for source in workflow['sources'])
        return {'version': 1, 'workflows': workflows, 'coverage': coverage}


def _source_priority(item):
    return item.get('priority', 0), item['line']


class SessionEvidence:
    def __init__(self, store, in_scope):
        self.store, self.episodes, self.current = store, [], None
        self.by_call, self.seen_requests = {}, set()
        self.cwd, self.partial = '', False
        self.in_scope = self.scope_seen = in_scope
        self.project_alias = None

    def set_directory(self, cwd, project_alias):
        in_scope = bool(project_alias and self.store.allowed_directory(cwd))
        if self.in_scope and (not in_scope or (self.project_alias and project_alias != self.project_alias)):
            self.current = None
        self.cwd, self.in_scope = cwd, in_scope
        self.project_alias = project_alias if in_scope else None
        self.scope_seen |= in_scope

    def boundary(self):
        self.current = None
        self.partial = True

    def _add_source(self, episode, item):
        if len(episode['sources']) >= MAX_BUFFERED_SOURCES:
            episode['gaps'].add('업무 근거의 표시 상한에 도달했습니다.')
            weakest = min(episode['sources'], key=_source_priority)
            if _source_priority(item) <= _source_priority(weakest):
                return
            episode['sources'].remove(weakest)
        episode['sources'].append(item)

    def request(self, raw, line, event_id, group_count):
        if not self.in_scope or event_id in self.seen_requests:
            return
        if len(self.seen_requests) >= MAX_EPISODES * 4:
            self.boundary()
            return
        self.seen_requests.add(event_id)
        excerpt = _safe_excerpt(raw, self.store.clean)
        if not excerpt:
            self.current = None
            return
        analysis = request_steps(raw, self.store.clean)
        subject = analysis.get('subject', '')
        same_subject = bool(subject and self.current and self.current['subject'] == subject)
        explicit_reference = bool(_FOLLOWUP.match(raw) or analysis.get('result_reference') == 'prior_result')
        inherit = self.current and not self.current['ambiguous'] and group_count < 2 and not analysis.get('explicit_switch') and (same_subject or explicit_reference)
        if not inherit:
            if len(self.episodes) >= MAX_EPISODES:
                self.boundary()
                return
            first = re.split(r'[\n.!?](?:\s|$)', excerpt, maxsplit=1)[0]
            self.current = {'key': event_id, 'subject': subject, 'title': self.store.clean(subject or first, 90),
                            'sources': [], 'calls': {}, 'ambiguous': group_count > 1, 'gaps': set()}
            self.episodes.append(self.current)
        self._add_source(self.current, {'kind': 'request', 'label': '', 'line': line, 'text': excerpt,
                                       'priority': 12 if not inherit else 9})

    def observe(self, row, line, *, allow_calls=True, max_calls=MAX_CALLS):
        if not self.in_scope:
            return
        current = self.current
        kind = row.get('type')
        message = row.get('message') if kind == 'assistant' else row.get('payload') if kind == 'response_item' else None
        if (current and not current['ambiguous'] and isinstance(message, dict)
                and (kind == 'assistant' or (message.get('role') == 'assistant' and message.get('type') == 'message'))):
            body = _safe_excerpt(_texts(message.get('content')), self.store.clean, 900)
            if body:
                self._add_source(current, {'kind': 'assistant', 'label': '', 'line': line, 'text': body})
        call_count = 0
        for category, native_id, name, payload in tool_records(row):
            if not isinstance(native_id, str) or not native_id or len(native_id) > 1024:
                continue
            call_id = _hash(native_id)
            if category == 'result':
                if call_id in self.by_call:
                    self._result(self.by_call[call_id], payload, line)
                continue
            call_count += 1
            if (not current or current['ambiguous'] or not allow_calls or call_count > max_calls
                    or not isinstance(name, str) or not NAME.fullmatch(name) or self.store.clean(name, 100) != name):
                continue
            if call_id in self.by_call:
                existing = self.by_call[call_id]
                if existing['episode'] is not current or existing['signature'] != self._signature(name, payload):
                    existing['conflict'] = True
                    existing['status'] = existing['source']['status'] = 'unconfirmed'
                    if result := existing.get('result_source'):
                        result['status'] = 'unconfirmed'
                        result['text'] = '호출에 대응하는 결과를 확인할 수 없습니다.'
                    existing['episode']['gaps'].add('서로 다른 호출이 같은 식별자를 사용하여 결과 연결을 보류했습니다.')
                continue
            if len(self.by_call) >= MAX_CALLS:
                current['gaps'].add('업무 호출의 수집 한도에 도달했습니다.')
                continue
            call = self._call(current, name, payload, line)
            self.by_call[call_id] = current['calls'][call_id] = call

    @staticmethod
    def _signature(name, payload):
        return _hash(name + ':' + json.dumps(payload, ensure_ascii=False, separators=(',', ':')))

    def _call(self, episode, name, payload, line):
        args = _arguments(payload)
        tool = name.rsplit('.', 1)[-1].lower()
        artifact = args.get('file_path', args.get('path', '')) if tool in _FILE_TOOLS else ''
        edit = tool in ('edit', 'multiedit')
        value = args.get('new_string') if edit else args.get('content')
        if tool == 'apply_patch':
            artifact, value, edit = _patch_target(payload if isinstance(payload, str) else args.get('patch'))
        artifact = artifact if isinstance(artifact, str) and artifact.lower().endswith('.md') else ''
        skill = args.get('skill') if tool == 'skill' else ''
        skill = skill if isinstance(skill, str) and _SKILL.fullmatch(skill) else ''
        operation, target = describe(name, args, self.store.clean)
        role = _FILE_TOOLS.get(tool, 'output' if tool == 'apply_patch' else 'guide' if skill else 'input')
        snapshot = ''
        if artifact and role == 'output':
            snapshot = _safe_excerpt(value, self.store.clean)
        # Do not label out-of-scope files as included documents. The limited action
        # target is still only the standalone trace's already-allowed safe basename.
        metadata = _tool_metadata(args, self.store.clean, connected=name.lower().startswith(('mcp_', 'mcp.')))
        summary = operation + ((' / ' + target) if target else '')
        source = {'kind': 'tool_call', 'role': 'input', 'status': 'unconfirmed', 'tool': name,
                  'label': name, 'line': line, 'detail': f'호출 {line}행',
                  'text': summary + ('\n' + metadata if metadata else ''),
                  'priority': 8 if metadata or artifact or skill else 1}
        self._add_source(episode, source)
        return {'name': name, 'cwd': self.cwd, 'line': line, 'role': role, 'artifact': artifact, 'skill': skill,
                'status': 'unconfirmed', 'snapshot': snapshot, 'snapshot_partial': isinstance(value, str) and len(value) > MAX_TEXT,
                'edit': edit, 'episode': episode, 'source': source,
                'signature': self._signature(name, payload), 'conflict': False}

    def _result(self, call, payload, line):
        if call['conflict']:
            return
        status = result_state(payload)
        previous = call.get('result_source')
        if previous:
            if status != previous['status']:
                call['status'] = call['source']['status'] = previous['status'] = 'unconfirmed'
                previous['text'] = '서로 다른 결과 상태가 기록되어 확인이 필요합니다.'
                call['episode']['gaps'].add('같은 호출에서 상충한 결과를 발견했습니다.')
            return
        call['status'] = call['source']['status'] = status
        value = payload.get('content', payload.get('output', payload)) if isinstance(payload, dict) else payload
        if status == 'returned' and call['role'] in ('guide', 'input') and (call['artifact'] or call['skill']):
            raw = _texts(value)
            if call['skill']:
                base = re.match(r'\s*(?:Launching skill:[^\r\n]*\r?\n\s*)?Base directory for this skill:\s*([^\r\n]+)', raw)
                if base:
                    call['skill_path'] = str(Path(base[1].strip().strip('`"')) / 'SKILL.md')
                    raw = raw[base.end():].strip()
                else:
                    raw = ''
            if raw:
                call['snapshot'] = _safe_excerpt(raw, self.store.clean)
                call['snapshot_partial'] = len(raw) > MAX_TEXT
                call['snapshot_line'] = line
        metadata = _tool_metadata(value, self.store.clean, output=True)
        caption = '오류 응답 관찰' if status == 'error' else '도구 응답 관찰'
        source = {'kind': 'tool_result', 'role': 'output', 'status': status, 'tool': call['name'],
                  'label': call['name'], 'line': line, 'detail': f'호출 {call["line"]}행의 응답',
                  'text': caption + ('\n' + metadata if metadata else ''),
                  'priority': 8 if metadata or call['artifact'] or call['skill'] or status == 'error' else 1}
        call['result_source'] = source
        self._add_source(call['episode'], source)
