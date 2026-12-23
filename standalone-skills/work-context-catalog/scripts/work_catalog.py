"""On-demand bounded inventory of approved work-context roots; stdlib only."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from work_report import render_report, render_markdown, normalized_topics
from work_process import MAX_REQUESTS, request_steps, sanitize_request, summarize_work
from work_execution import ExecutionTrace, MAX_EXECUTIONS, merge_executions, sanitize_execution
from work_evidence import EvidenceStore, inspect_case

LIMITS = {"files": 1500, "entries": 10000, "depth": 8, "total_bytes": 16 * 1024 * 1024,
          "file_bytes": 512 * 1024, "session_files": 20000, "session_entries": 200000,
          "session_bytes": 2 * 1024 * 1024 * 1024, "line_bytes": 1024 * 1024,
          "session_events": 200000, "catalog_bytes": 256 * 1024 * 1024}
SKIP_DIRS = {'.git', '.svn', 'node_modules', '__pycache__', '.venv', 'venv', 'build', 'dist',
             '.cache', 'cache', 'tool-results', 'logs', 'screenshots', 'images'}
# Claude persists these bookkeeping records between the human request and calls.
# They are not new requests. Ignore their bodies, including rendered attachments.
PASSIVE_CLAUDE_RECORDS = {
    'attachment', 'last-prompt', 'atis-latch', 'cost-state', 'mode',
    'permission-mode', 'ai-title', 'api-request', 'api-request-shape', 'api-request-route',
    'api-request-blob', 'file-history-delta', 'session-owner', 'tools-used', 'data-flow-records',
}
TOPICS = {
    '자료 분석·정리': ('엑셀', 'excel', 'csv', '데이터', '집계', '전처리', '분석', 'query', 'sql'),
    '문서·보고': ('보고서', '리포트', 'ppt', 'presentation', 'slides', '문서', '발표', '요약'),
    '웹·업무 자동화': ('자동화', 'automation', 'browser', 'chrome', '크롬', '브라우저', '웹'),
    '개발·도구 제작': ('개발', '코드', 'python', 'typescript', 'mcp', '도구', '테스트', 'debug'),
    '지식·업무 기준': ('지식', '기억', 'knowledge', 'memory', '규정', '업무 방식', '용어'),
    '소통·일정': ('메일', 'outlook', 'email', '일정', 'calendar', '회의'),
}


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode('utf-8')).hexdigest()


def clean(value, limit=180):
    text = str(value or '')
    text = re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-]*PRIVATE KEY-----|$)', '[개인키 가림]', text)
    text = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', '[인증정보 가림]', text)
    text = re.sub(r'(?i)([\"\']?(?:api[_ -]?key|token|password|secret|authorization)[\"\']?\s*[=:]\s*)([\"\'])(.*?)\2', r'\1"[인증정보 가림]"', text)
    text = re.sub(r'(?i)\b(?:sk-ant-|sk-|ghp_|github_pat_|glpat-)[A-Za-z0-9_\-]{8,}', '[인증정보 가림]', text)
    text = re.sub(r'(?i)\b(?:bearer\s+|(?:api[_ -]?key|token|password|secret|authorization)\s*[=:]\s*)[^\s,;]+', '[인증정보 가림]', text)
    text = re.sub(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', '[메일 가림]', text)
    text = re.sub(r'(?i)https?://[^\s<>"\)]+', '[주소 가림]', text)
    text = re.sub(r'(?i)(?:[A-Z]:[\\/]|/(?:home|Users)/)[^\r\n<>"\t]+', '[경로 가림]', text)
    text = re.sub(r'[A-Za-z0-9+/]{100,}={0,2}', '[긴 인코딩 값 가림]', text)
    return ' '.join(text.replace('\x00', '').split())[:limit]


def topics(text):
    sample = text[:32000].lower()
    return [name for name, terms in TOPICS.items() if any(term in sample for term in terms)] or ['미분류']


def no_links(path):
    for item in (path, *path.parents):
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('연결 경로 제외')


def location(alias, path, root):
    return {"root": alias, "path": clean(path.relative_to(root).as_posix(), 360)}


def imported_origin(value):
    root, path = str(value.get('root', '')), str(value.get('path', ''))
    # Imported summaries are untrusted. Never turn absolute/traversal paths into links.
    if not re.fullmatch(r'[A-Za-z0-9_/-]{1,100}', root) or path.startswith(('/', '\\')) or re.match(r'^[A-Za-z]:', path) or '..' in path.replace('\\', '/').split('/'):
        return '[원본 경로 가림]'
    return clean(root + '/' + path, 360)


def md_kind(path):
    parts = {p.lower() for p in path.parts}
    name = path.name.lower()
    if name == 'skill.md':
        return 'skill'
    if name in ('claude.md', 'agents.md'):
        return 'instruction'
    if parts & {'memory', 'memories', 'learning'} or name.startswith('memory'):
        return 'memory'
    if parts & {'knowledge', 'knowledge-base', 'knowledge_base'}:
        return 'knowledge'
    return 'reference'


def md_header(text, fallback):
    lines = text[:16000].splitlines()
    metadata = {}
    body = lines
    # Only bounded frontmatter is metadata. A body line saying name/title is data.
    if lines and lines[0].strip() == '---':
        closing = next((i for i, line in enumerate(lines[1:81], 1) if line.strip() == '---'), None)
        if closing is not None:
            frontmatter, body = lines[1:closing], lines[closing + 1:]
            for index, line in enumerate(frontmatter):
                match = re.match(r'^(name|title|description|summary)\s*:\s*(.*)$', line)
                if not match:
                    continue
                key, value = match.groups()
                if value in ('|', '>', '|-', '>-'):
                    continuation = []
                    for next_line in frontmatter[index + 1:]:
                        if next_line and not next_line[0].isspace():
                            break
                        continuation.append(next_line.strip())
                    value = ' '.join(continuation)
                metadata[key] = value.strip().strip('\"\'')
    title = metadata.get('name') or metadata.get('title')
    title = title or next((line.lstrip('# ').strip() for line in body if line.startswith('# ')), fallback)
    description = metadata.get('description') or metadata.get('summary', '')
    return clean(title, 100), clean(description, 180)


class Collector:
    def __init__(self, limits=None, include_sessions=True, include_intents=False, collect_knowledge=False,
                 session_scope='account', since=None, history=False):
        self.limits = dict(LIMITS, **(limits or {}))
        self.include_sessions = include_sessions
        self.session_scope = session_scope
        self.since = since
        self.include_intents = include_intents
        self.roots, self.assets, self.sessions = [], {}, {}
        self.warnings, self.read_bytes, self.file_count, self.entries = Counter(), 0, 0, 0
        self.seen_roots = set()
        self.project_roots = []
        self.session_stats = Counter()
        self.session_skips = Counter()
        self.session_flags = {}
        self.session_bytes = 0
        self.session_event_count = 0
        self.seen_session_files = set()
        self.auto_discovery = False
        self.import_bytes = 0
        self._evidence = EvidenceStore(clean, no_links) if collect_knowledge and include_sessions else None
        self.history = None
        self.review_names = False
        self.project_log_root = None
        self.history_prefixes = {}
        self.case_refs = {}
        self.discover_cases = False
        self.case_quotes = {}
        self.capture_sheets = False
        self.sheets = {}
        if history:
            from work_account import History
            self.history = History()

    def knowledge_evidence(self):
        if self._evidence is None:
            return {'version': 1, 'workflows': [], 'coverage': {}}
        return self._evidence.bundle()

    def approved_project(self, cwd):
        if not isinstance(cwd, str) or not os.path.isabs(cwd):
            return None
        candidate = os.path.normcase(os.path.normpath(cwd))
        for root, alias in sorted(self.project_roots, key=lambda pair: len(pair[0]), reverse=True):
            try:
                if os.path.commonpath([candidate, root]) == root:
                    return alias
            except ValueError:
                continue
        return None

    def read(self, path, limit, prefix=False):
        remaining = self.limits['total_bytes'] - self.read_bytes
        if remaining <= 0:
            self.warnings['읽기 총량 상한'] += 1
            return None
        no_links(path)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError('regular file required')
        cap = min(limit, remaining)
        with path.open('rb') as stream:
            payload = stream.read(cap + 1)
        self.read_bytes += min(len(payload), cap)
        if len(payload) > cap:
            self.warnings['파일 크기 또는 읽기 총량 상한'] += 1
            return payload[:cap].rsplit(b'\n', 1)[0] if prefix and b'\n' in payload[:cap] else None
        return payload

    def add_root(self, raw, scope, sessions_only=False, provider=None, *, project_history=False):
        candidate = Path(raw).expanduser().absolute()
        try:
            no_links(candidate)
            root = candidate.resolve(strict=True)
            if not root.is_dir():
                raise ValueError('폴더 아님')
        except (OSError, ValueError):
            self.warnings['읽을 수 없거나 연결된 시작 폴더'] += 1
            return
        identity = os.path.normcase(str(root))
        if identity in self.seen_roots:
            self.warnings['중복 시작 폴더 제외'] += 1
            return
        self.seen_roots.add(identity)
        alias = f'{scope}-{len(self.roots) + 1:02d}'
        root_info = {'id': alias, 'scope': scope, 'environment': provider or '미확인',
                     'sessions_only': sessions_only}
        self.roots.append(root_info)
        if scope == 'project':
            self.project_roots.append((identity, alias))
            if project_history:
                # This root is only a cwd boundary. Do not ingest work files, earlier reports,
                # copies of conversations or test fixtures as if they were Claude sessions.
                root_info.update(environment='현재 업무 폴더', sessions_only=True)
                return
        if project_history:
            from work_request_history import _SID
        if self._evidence is not None:
            self._evidence.register(root, alias, scope, sessions_only)
        environment = set()
        pending = [(root, 0)]
        while pending:
            folder, depth = pending.pop()
            try:
                no_links(folder)
                with os.scandir(folder) as iterator:
                    for entry in iterator:
                        self.entries += 1
                        entry_cap = self.limits['session_entries'] if self.include_sessions else self.limits['entries']
                        if self.entries > entry_cap:
                            self.warnings['디렉터리 항목 상한'] += 1
                            return
                        path = Path(entry.path)
                        try:
                            if project_history and (path.suffix != '.jsonl' or not _SID.fullmatch(path.stem)):
                                continue
                            no_links(path)
                            if (entry.name.lower() in SKIP_DIRS or (folder.name.lower() == 'work-context-catalog'
                                    and entry.name.lower() in ('outputs', '.work'))
                                    or re.search(r'(?i)(credential|secret|token|password)|^\.env', entry.name)):
                                self.warnings['기본 제외 파일·폴더'] += 1
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if project_history:
                                    continue
                                if sessions_only and provider == 'Claude 세션' and entry.name.lower() == 'subagents':
                                    self.session_stats['subagent_folders_excluded'] += 1
                                    continue
                                if depth < self.limits['depth']:
                                    pending.append((path, depth + 1))
                                else:
                                    self.warnings['탐색 깊이 상한'] += 1
                                continue
                            if not entry.is_file(follow_symlinks=False):
                                self.warnings['일반 파일 아닌 항목 제외'] += 1
                                continue
                            # On Windows DirEntry.stat can report zero for st_nlink.
                            if project_history and path.stat().st_nlink != 1:
                                self.warnings['연결된 기록 제외'] += 1
                                continue
                            suffix = path.suffix.lower()
                            if sessions_only and suffix != '.jsonl':
                                continue
                            managed_json = suffix == '.json' and (scope == 'state' or set(p.lower() for p in path.relative_to(root).parts) & {'memory', 'memories', 'knowledge', 'learning'})
                            if suffix not in ('.md', '.jsonl') and not managed_json and entry.name.lower() not in ('settings.json', 'settings.local.json', '.mcp.json', 'config.toml'):
                                continue
                            if suffix == '.jsonl' and not self.include_sessions:
                                self.warnings['세션 미수집 (--no-sessions)'] += 1
                                continue
                            origin = location(alias, path, root)
                            if suffix == '.jsonl':
                                if self.history is not None and sessions_only:
                                    # Claude directory keys can contain an entire home path.
                                    origin['path'] = 'session-' + digest(path.relative_to(root).as_posix())[:16] + '.jsonl'
                                self.read_session(path, origin)
                                continue
                            if self.entries > self.limits['entries']:
                                self.warnings['자산 탐색 항목 상한 · 세션 탐색은 계속'] += 1
                                continue
                            if self.file_count >= self.limits['files']:
                                self.warnings['후보 파일 상한'] += 1
                                continue
                            self.file_count += 1
                            origin = location(alias, path, root)
                            if '.claude' in path.parts or entry.name.lower() == 'claude.md':
                                environment.add('Claude')
                            if '.codex' in path.parts or entry.name.lower() == 'agents.md':
                                environment.add('Codex/AGENTS')
                            if suffix == '.md':
                                payload = self.read(path, self.limits['file_bytes'])
                                if payload is not None:
                                    text = payload.decode('utf-8-sig')
                                    title, description = md_header(text, path.stem)
                                    key = digest(md_kind(path).encode() + b':' + payload.replace(b'\r\n', b'\n'))
                                    asset = self.assets.setdefault(key, {'id': key, 'kind': md_kind(path), 'title': title,
                                        'description': description, 'topics': topics(title + ' ' + description),
                                        'evidence': 'definition', 'origins': []})
                                    if origin not in asset['origins']:
                                        asset['origins'].append(origin)
                            else:
                                key = digest('configuration:' + identity + ':' + origin['path'])
                                self.assets.setdefault(key, {'id': key, 'kind': 'configuration', 'title': clean(entry.name),
                                    'description': '관리 JSON 존재만 확인. 본문 형식은 미지원·내용 미수집.' if managed_json else '파일 존재만 확인. 설정·비밀값은 읽지 않음.', 'topics': ['미분류'],
                                    'evidence': 'definition', 'origins': []})['origins'].append(origin)
                                if managed_json:
                                    self.warnings['관리 JSON 내용 미수집'] += 1
                        except (OSError, UnicodeError, ValueError, RecursionError):
                            self.warnings['접근 거절·연결 경로·텍스트 형식 오류'] += 1
            except OSError:
                self.warnings['폴더 읽기 실패'] += 1
        root_info['environment'] = provider or ', '.join(sorted(environment)) or ('명시한 프로필' if scope == 'profile' else '일반 파일 기반')

    def read_session(self, path, origin):
        identity = os.path.normcase(str(path.absolute()))
        prefix = ''
        if self.project_log_root is not None and path.parent == self.project_log_root:
            from work_request_history import _SID
            if _SID.fullmatch(path.stem):
                prefix = path.stem[:8]
                duplicate = prefix in self.history_prefixes
                self.history_prefixes[prefix] = None
        self.session_stats['files_found'] += 1
        if self.since is not None and path.stat().st_mtime < self.since:
            self.session_skips['before_modified_since'] += 1
            return
        if identity in self.seen_session_files:
            self.session_skips['same_file_already_scanned'] += 1
            return
        if self.session_stats['files_scanned'] >= self.limits['session_files']:
            self.warnings['세션 파일 상한'] += 1
            self.session_skips['file_limit'] += 1
            return
        if self.session_bytes >= self.limits['session_bytes']:
            self.warnings['세션 읽기 총량 상한'] += 1
            self.session_skips['byte_limit'] += 1
            return
        no_links(path)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError('regular session file required')
        self.seen_session_files.add(identity)
        self.session_stats['files_scanned'] += 1
        session_id, events, intents, labels, tools = None, set(), [], set(), defaultdict(set)
        session_ids = set()
        directories, pending_notes = set(), []
        mentioned = {}
        quotes = {}
        # The map can cover every project. Only the matching local project log
        # can trigger a directory scan or provide evidence for its case files.
        if prefix and self.discover_cases:
            self.case_refs = {folder: {} for folder in _project_cases(Path.cwd(), self)}
            self.discover_cases = False
            self.capture_sheets = bool(self.case_refs)
        capture_sheets = self.capture_sheets and (self.project_log_root is None or bool(prefix))
        readings, sheets = {}, {}
        scope_dirs = set()
        signals = {}
        if self.history is not None:
            from work_actions import invocation, requested_actions, call_labels, business_intent, receipt_actions
            from work_candidates import extract_candidates
            from work_skill_hints import embedded_hints
            from work_decisions import action_key, audit_state, read_intent

            def remember_body(content, key):
                if not key or len(signals) >= self.limits['session_events']:
                    return
                name, hints = embedded_hints(extract_user_text(content))
                if hints:
                    signals.setdefault((key, name), (line_number, name, hints))

            def business_call(event, payload):
                if capture_sheets and event['tool'].lower() == 'read' and isinstance(payload, dict):
                    raw = payload.get('file_path')
                    if (isinstance(raw, str) and len(raw) <= 1024 and len(event['request_ids']) == 1
                            and re.search(r'(^|[/\\])업무서\.md$', raw, re.I)):
                        readings[event['id']] = (event['request_ids'][0], raw, cwd)
                observed = call_labels(event, payload, clean)
                if observed:
                    signals[event['id']] = (line_number, action_key(event, payload), observed)
        projects = {origin['root']} if origin['root'].startswith('project-') else set()
        unmatched_cwd = False
        confirmed_cwd = False
        seen_counts = Counter()
        flags = {'meaningful': False, 'ambiguous': False, 'greeting': False, 'context': False}
        file_hash = hashlib.sha256()
        partial = [False]
        work_requests, request_ids, user_ordinal = [], set(), 0
        workflow_partial = False
        trace = ExecutionTrace(clean, self.limits['session_events'])
        evidence = self._evidence.session(origin['root'].startswith('project-')) if self._evidence is not None else None

        def lines(stream):
            # Bounded memory, but not a prefix sample: drain an oversized JSONL row
            # and resume at its next newline so late work is still examined.
            line_number = 0
            while True:
                remaining = self.limits['session_bytes'] - self.session_bytes
                if remaining <= 0:
                    if stream.tell() < path.stat().st_size:
                        self.warnings['세션 읽기 총량 상한'] += 1
                        partial[0] = True
                    return
                raw = stream.readline(min(self.limits['line_bytes'] + 1, remaining))
                if not raw:
                    return
                line_number += 1
                self.session_bytes += len(raw)
                file_hash.update(raw)
                self.session_stats['lines_scanned'] += 1
                oversized = len(raw) > self.limits['line_bytes']
                unterminated = not raw.endswith(b'\n') and stream.tell() < path.stat().st_size
                if oversized or unterminated:
                    # A skipped row may contain a new human turn. Do not attach
                    # subsequent calls to an earlier, unrelated work request.
                    trace.set_requests([])
                    trace.partial = True
                    if evidence:
                        evidence.boundary()
                    while not raw.endswith(b'\n') and stream.tell() < path.stat().st_size:
                        remaining = self.limits['session_bytes'] - self.session_bytes
                        if remaining <= 0:
                            break
                        raw = stream.readline(min(65536, remaining))
                        self.session_bytes += len(raw)
                        file_hash.update(raw)
                        if not raw:
                            break
                    self.warnings['세션 한 줄 상한 또는 총량 경계'] += 1
                    self.session_stats['oversized_or_partial_lines'] += 1
                    partial[0] = True
                    continue
                yield line_number, raw

        with path.open('rb') as stream:
          for line_number, raw in lines(stream):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
                if not isinstance(row, dict):
                    flags['ambiguous'] = True
                    trace.set_requests([])
                    trace.partial = True
                    if evidence:
                        evidence.boundary()
                    continue
                if row.get('isSidechain') is True:
                    self.warnings['하위 작업자 세션 이벤트 제외'] += 1
                    continue
                if (self.history is not None and row.get('isMeta') is True and row.get('type') == 'user'
                        and isinstance(row.get('message'), dict) and len(trace.context) == 1):
                    remember_body(row['message'].get('content'), trace.context[0])
                if row.get('isMeta') is True or (self.history is not None and
                        (row.get('isCompactSummary') or row.get('isSynthetic') or row.get('isVisibleInTranscriptOnly'))):
                    flags['context'] = True
                    continue
                cwd = row.get('cwd')
                if row.get('type') in ('session_meta', 'turn_context') and isinstance(row.get('payload'), dict):
                    cwd = row['payload'].get('cwd', cwd)
                if cwd:
                    if capture_sheets and isinstance(cwd, str) and len(scope_dirs) < 3:
                        scope_dirs.add(Path(cwd))
                    if self.history is not None and len(directories) < 2:
                        directory = self.history.directory(cwd)
                        if directory:
                            directories.add(directory)
                    project = self.approved_project(cwd)
                    if self.session_scope == 'project' and not project:
                        self.session_skips['outside_or_mixed_project'] += 1
                        return
                    confirmed_cwd = bool(project)
                    if evidence and isinstance(cwd, str) and row.get('type') in ('session_meta', 'turn_context', 'user', 'assistant'):
                        evidence.set_directory(cwd, project)
                    if project:
                        projects.add(project)
                    else:
                        unmatched_cwd = True
                if self.session_scope == 'project' and not confirmed_cwd:
                    continue
                if row.get('type') == 'session_meta':
                    meta = row.get('payload')
                    if isinstance(meta, dict) and isinstance(meta.get('id'), str):
                        session_id = meta['id']
                        if len(session_ids) < 2:
                            session_ids.add(session_id)
                    continue
                if isinstance(row.get('sessionId'), str):
                    session_id = row['sessionId']
                    if len(session_ids) < 2:
                        session_ids.add(session_id)
                event_type, user_text, tool_names = None, '', []
                user_content = None
                message = row.get('message')
                if row.get('type') == 'user' and isinstance(message, dict):
                    user_content = message.get('content')
                    # Tool result rows have the user envelope in Claude logs,
                    # but they are not human requests and must not move context.
                    contains_result = isinstance(user_content, list) and any(
                        isinstance(item, dict) and item.get('type') == 'tool_result' for item in user_content)
                    if not contains_result:
                        event_type = 'user'
                        user_text = extract_user_text(user_content)
                    else:
                        if self.history is not None:
                            for part in user_content:
                                if not isinstance(part, dict) or part.get('type') != 'tool_result' or part.get('is_error'):
                                    continue
                                uid = part.get('tool_use_id')
                                event = trace.by_call.get(digest('call:' + uid)) if isinstance(uid, str) and len(uid) <= 1024 else None
                                if event and event['id'] in readings:
                                    from work_route_spec import recorded_spec
                                    rid, filename, workdir = readings[event['id']]
                                    sheet = recorded_spec(part.get('content'))
                                    if sheet and isinstance(workdir, str):
                                        source = Path(workdir) / filename
                                        if source.parent in self.case_refs or not self.case_refs:
                                            if len(self.sheets) + len(sheets) < 24:
                                                sheets[event['id']] = (rid, source.parent, sheet, line_number)
                                            else:
                                                self.warnings['기록 속 업무서 24개 초과'] += 1
                                elif event and event['tool'].lower() == 'skill':
                                    remember_body(part.get('content'), event['id'])
                                elif event and event['id'] in signals and event['operation'] == 'Python 코드 실행':
                                    extra = receipt_actions(event['target'].lower(), part.get('content'))
                                    if extra:
                                        signals[(event['id'], 'receipt')] = (line_number, '', extra)
                                    if event['target'].lower() == 'audit.py' and '보고서 수치 검증' in signals[event['id']][2]:
                                        outcome = audit_state(part.get('content'))
                                        if outcome:
                                            signals[(event['id'], 'business', 'outcome')] = (line_number, outcome)
                        # A result-only fragment is evidence of some work even
                        # when its invocation/request is outside this fragment.
                        flags['ambiguous'] = True
                elif row.get('type') == 'assistant' and isinstance(message, dict):
                    content = message.get('content')
                    if isinstance(content, list):
                        tool_names = [item['name'] for item in content if isinstance(item, dict)
                                      and item.get('type') == 'tool_use' and isinstance(item.get('name'), str)]
                elif row.get('type') == 'response_item' and isinstance(row.get('payload'), dict):
                    item = row['payload']
                    if item.get('type') == 'message' and item.get('role') == 'user':
                        event_type, user_content = 'user', item.get('content')
                        user_text = extract_user_text(user_content)
                    elif item.get('type') in ('function_call', 'custom_tool_call') and isinstance(item.get('name'), str):
                        tool_names = [item['name']]
                    elif item.get('type') in ('function_call_output', 'custom_tool_call_output'):
                        flags['ambiguous'] = True
                    elif item.get('type') not in ('message', 'function_call_output', 'custom_tool_call_output', 'reasoning'):
                        flags['ambiguous'] = True
                if event_type == 'user':
                    original_text = user_text
                    user_text = remove_context_blocks(user_text)
                    if original_text and not user_text:
                        flags['context'] = True
                        self.warnings['주입된 환경·지침 형식의 user 이벤트 제외'] += 1
                    # An image/attachment/unknown user content is not an empty chat.
                    if isinstance(user_content, list) and any(isinstance(i, dict) and i.get('type') not in ('text', 'input_text') for i in user_content):
                        flags['ambiguous'] = True
                    if user_text:
                        flags['greeting' if pure_greeting(user_text) else 'meaningful'] = True
                        labels.update(topics(user_text))
                        if self.include_intents and len(intents) < 3:
                            excerpt = clean(user_text, 160)
                            if excerpt not in intents:
                                intents.append(excerpt)
                if not user_text and not tool_names:
                    if event_type == 'user':
                        trace.set_requests([])
                        trace.partial = True
                        if evidence:
                            evidence.boundary()
                    trace.observe(row, '', allow_calls=False)
                    known_types = {'session_meta', 'turn_context', 'response_item', 'event_msg', 'user', 'assistant', 'system', 'summary', 'progress', 'file-history-snapshot', 'queue-operation'}
                    if row.get('type') not in known_types | PASSIVE_CLAUDE_RECORDS:
                        flags['ambiguous'] = True
                        trace.set_requests([])
                        trace.partial = True
                        if evidence:
                            evidence.boundary()
                    elif evidence:
                        evidence.observe(row, line_number, allow_calls=False)
                    continue
                if any(name.lower() not in ('toolsearch', 'tool_search') for name in tool_names):
                    flags['meaningful'] = True
                # Hash, do not retain tool args/results or unredacted conversation text.
                signature = digest(json.dumps([row.get('timestamp'), row.get('uuid'), event_type, user_text, tool_names], ensure_ascii=False))
                if self.session_event_count >= self.limits['session_events']:
                    self.warnings['세션 이벤트 보관 상한 · 이후 줄 분류는 계속'] += 1
                    partial[0] = True
                    trace.observe(row, signature, allow_calls=False)
                    if user_text:
                        trace.set_requests([])
                        if evidence:
                            evidence.boundary()
                    if evidence:
                        evidence.observe(row, line_number, allow_calls=False)
                    continue
                seen_counts[signature] += 1
                native_id = row.get('uuid')
                if not native_id and isinstance(row.get('payload'), dict):
                    native_id = row['payload'].get('call_id') or row['payload'].get('id')
                event_id = digest('event:' + native_id) if isinstance(native_id, str) else digest(signature + ':' + str(seen_counts[signature]))
                remaining_events = self.limits['session_events'] - self.session_event_count
                event_cost = int(bool(user_text)) + len(tool_names)
                if event_cost > remaining_events:
                    tool_names = tool_names[:max(0, remaining_events - int(bool(user_text)))]
                    partial[0] = True
                    self.warnings['세션 이벤트 보관 상한 · 이후 줄 분류는 계속'] += 1
                self.session_event_count += min(event_cost, remaining_events)
                if user_text:
                    events.add(event_id)
                    current_requests = []
                    if event_id not in request_ids:
                        request_ids.add(event_id)
                        # Capture order while streaming; sorted event hashes do
                        # not encode chronology. Keep normalized labels only.
                        user_ordinal += 1
                        human_turn = self.history is not None and original_text.strip() == user_text and self.history.human(row)
                        notes = extract_candidates(user_text) if human_turn else []
                        blocks = re.split(r'(?=별개로|별개(?:의)? 업무(?:야|로)|다른 업무로|다른 작업으로)', user_text)
                        for block_index, block in enumerate(b for b in blocks if b.strip()):
                            if pure_greeting(block):
                                continue
                            skill, intent = invocation(block) if self.history is not None else ('', block)
                            if self.history is not None and not skill and re.fullmatch(
                                    r'\s*(?:응|네|예|알겠어|수고했어|오케이|ok)[\s.!~]*', block, re.I):
                                continue
                            if skill in {'compact', 'clear', 'context', 'cost', 'help', 'usage', 'status',
                                         'model', 'resume', 'mcp'} and not intent:
                                continue
                            if len(work_requests) >= MAX_REQUESTS:
                                workflow_partial = True
                                continue
                            policy = None
                            if self.history is not None:
                                if human_turn:
                                    intent, policy = read_intent(intent)
                                    # A preference and an assignment can share one turn. Remove
                                    # only the complete note, never an attached decision rule.
                                    if notes and not (policy and policy.get('rules')):
                                        intent = ' '.join(intent.split())
                                        for _, sentence in notes:
                                            intent = intent.replace(sentence, ' ', 1)
                                context = {}
                                intent = business_intent(intent, skill, context=context)
                            verbs = [] if self.history is not None else None
                            summary = request_steps(intent, clean, verbs=verbs)
                            summary.update(id=digest(event_id + ':work:' + str(block_index)), ordinal=user_ordinal * 100 + block_index)
                            work_requests.append(sanitize_request(summary, clean))
                            current_requests.append(summary['id'])
                            if self.history is not None:
                                labels_for_work = requested_actions(skill, intent, summary, verbs, context=context)
                                if self.review_names and human_turn and intent and skill != 'work-context-catalog':
                                    from work_naming import purpose_hint
                                    hint, activity = purpose_hint(intent, clean)
                                    if hint:
                                        signals[summary['id'], 'goal'] = hint
                                        if activity and not labels_for_work and not context and not policy:
                                            labels_for_work = [activity]
                                if context:
                                    signals[summary['id'], 'business', 'assignment'] = context['assignment']
                                if policy:
                                    signals[summary['id'], 'business', 'policy'] = policy
                                    if not labels_for_work and policy['rules']:
                                        labels_for_work = ['조건별 업무 판단']
                                signals[summary['id']] = (line_number, skill, labels_for_work)
                        if self.history is not None and original_text.strip() == user_text:
                            for kind, sentence in notes:
                                pending_notes.append((kind, sentence, event_id, line_number,
                                                      current_requests[0] if len(current_requests) == 1 else None))
                            if capture_sheets and self.case_refs and self.history.human(row) and isinstance(cwd, str):
                                # Only match paths supplied by the caller. Log text never supplies a file to open.
                                for folder in self.case_refs:
                                    if folder.parent == Path(cwd) and re.search(
                                            r'(?<![\w./\\-])' + re.escape(folder.name) + r'[/\\]업무서\.md(?:[을를의와과]|에서|대로)?(?![\w./\\-])',
                                            user_text, re.I if os.name == 'nt' else 0):
                                        mentioned.setdefault(folder, line_number)
                                        if self.project_log_root and line_number == mentioned[folder]:
                                            from work_history_links import _text
                                            if excerpt := _text(row, []):
                                                quotes[folder] = excerpt
                    else:
                        # Repeated envelopes refer to the same captured request.
                        prefix_ids = {digest(event_id + ':work:' + str(i)) for i in range(MAX_REQUESTS)}
                        current_requests = [request['id'] for request in work_requests if request['id'] in prefix_ids]
                    trace.set_requests(current_requests)
                    if evidence and not pure_greeting(user_text):
                        evidence.request(user_text, line_number, event_id, len(current_requests))
                trace.observe(row, event_id, allow_calls=bool(tool_names), max_calls=len(tool_names),
                              on_call=business_call if self.history is not None else None)
                if evidence:
                    evidence.observe(row, line_number, allow_calls=bool(tool_names), max_calls=len(tool_names))
                for index, name in enumerate(tool_names):
                    name = clean(name, 100)
                    if name not in tools and len(tools) >= 500:
                        self.warnings['세션 도구 종류 상한'] += 1
                        partial[0] = True
                        continue
                    if re.fullmatch(r'[A-Za-z0-9_.:/-]{1,100}', name):
                        tools[name].add(digest(event_id + ':' + str(index)))
            except (ValueError, TypeError, UnicodeError, RecursionError):
                self.warnings['세션 JSONL 형식 오류'] += 1
                partial[0] = True
                trace.set_requests([])
                trace.partial = True
                if evidence:
                    evidence.boundary()
        if self.session_scope == 'project' and (not confirmed_cwd or partial[0]):
            self.session_skips['unconfirmed_project'] += 1
            return
        if len(session_ids) > 1:
            self.warnings['한 파일의 복수 세션 ID · 혼합 기록 제외'] += 1
            self.session_skips['mixed_session_ids'] += 1
            return
        flags['ambiguous'] = flags['ambiguous'] or partial[0]
        if partial[0]:
            self.session_stats['partial_files'] += 1
        if any(name.lower() not in ('toolsearch', 'tool_search') for name in tools):
            flags['meaningful'] = True
        if tools and not flags['greeting'] and not flags['meaningful']:
            flags['ambiguous'] = True
        key = digest('session:' + session_id) if session_id else file_hash.hexdigest()
        if prefix and not duplicate and not partial[0] and session_id == path.stem:
            self.history_prefixes[prefix] = key
        if self.history is not None:
            if not partial[0]:
                if capture_sheets and not self.case_refs and len(scope_dirs) == 2:
                    for _, folder, _, _ in sheets.values():
                        if scope_dirs == {folder.parent, folder}:
                            directories = {self.history.directory(str(folder.parent))}
                            break
                for folder, line in mentioned.items():
                    parent = self.history.directory(str(folder.parent))
                    if scope_dirs <= {folder.parent, folder}:
                        self.case_refs[folder].setdefault(key, line)
                        if folder in quotes:
                            self.case_quotes[folder, key] = quotes[folder]
                        directories = {parent}
                completed = {e['id'] for e in trace.events.values() if e['status'] == 'returned'}
                for eid, (rid, folder, sheet, line) in sheets.items():
                    if eid in completed and (not self.case_refs or key in self.case_refs[folder]):
                        self.sheets[key, eid] = (folder, sheet, line)
                        signals[rid, 'sheet-title'] = sheet[0]
            self.history.accept(key, directories, pending_notes, signals)
        if evidence:
            self._evidence.finish(evidence, key, partial[0])
        previous = self.session_flags.setdefault(key, dict.fromkeys(flags, False))
        for name, value in flags.items():
            previous[name] = previous[name] or value
        record = self.sessions.setdefault(key, {'id': key, 'evidence': 'observed_calls', 'origins': [],
            'user_events': [], 'tool_events': {}, 'topics': [], 'intents': [], 'project_roots': [], 'unmapped_project': False,
            'work_requests': [], 'workflow_partial': False, 'execution_events': [], 'execution_partial': False})
        if origin not in record['origins']:
            record['origins'].append(origin)
        record['user_events'] = sorted(set(record['user_events']) | events)
        record['topics'] = sorted(set(record['topics']) | labels)
        record['project_roots'] = sorted(set(record['project_roots']) | projects)
        record['unmapped_project'] = record['unmapped_project'] or unmatched_cwd or not projects
        record['intents'] = list(dict.fromkeys(record['intents'] + intents))[:3]
        known_requests = {r['id'] for r in record.setdefault('work_requests', [])}
        record['work_requests'].extend(r for r in work_requests if r['id'] not in known_requests)
        if len(record['work_requests']) > MAX_REQUESTS:
            record['work_requests'] = sorted(record['work_requests'], key=lambda r: r['ordinal'])[:MAX_REQUESTS]
            workflow_partial = True
        record['workflow_partial'] = record.get('workflow_partial', False) or workflow_partial or partial[0]
        try:
            record['execution_events'] = merge_executions(record.get('execution_events', []), trace.events.values())
        except ValueError:
            # Conflicting copies remain visible as a partial trace; do not
            # replace prior observations with a different reconstructed story.
            self.warnings['실행 기록 사본 충돌 또는 보관 상한'] += 1
            trace.partial = True
        record['execution_partial'] = record.get('execution_partial', False) or trace.partial or partial[0]
        if trace.partial:
            self.warnings['실행 상세 한도 또는 형식 미지원'] += 1
        if workflow_partial:
            self.warnings['업무 단계 요약 한도 · 세션 집계는 계속'] += 1
        for name, ids in tools.items():
            record['tool_events'][name] = sorted(set(record['tool_events'].get(name, [])) | ids)

    def add_catalog(self, raw):
        path = Path(raw).absolute()
        old_assets, old_sessions, old_roots = self.assets, self.sessions, self.roots
        old_flags = self.session_flags
        try:
            no_links(path)
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError('regular catalog required')
            remaining = self.limits['catalog_bytes'] - self.import_bytes
            size = path.stat().st_size
            if size > remaining:
                raise ValueError('catalog byte cap')
            with path.open('rb') as stream:
                payload = stream.read(min(size + 1, remaining + 1))
            self.import_bytes += len(payload)
            if len(payload) > remaining or len(payload) != size:
                raise ValueError('catalog byte cap')
            value = json.loads(payload) if payload is not None else None
            if not isinstance(value, dict) or value.get('schema_version') != 1 or value.get('kind') != 'work-context-catalog':
                raise ValueError('invalid catalog')
            # All-or-nothing import: malformed input must not leave partial rows.
            self.assets = json.loads(json.dumps(self.assets))
            self.sessions = json.loads(json.dumps(self.sessions))
            self.roots = list(self.roots)
            self.session_flags = {key: dict(flags) for key, flags in self.session_flags.items()}
            alias = f'import-{len(self.roots) + 1:02d}'
            self.roots.append({'id': alias, 'scope': 'import', 'environment': '검토된 내보내기'})
            for kind, target in (('assets', self.assets), ('sessions', self.sessions)):
                records = value.get(kind, [])
                record_cap = self.limits['session_files'] if kind == 'sessions' else self.limits['files']
                if not isinstance(records, list) or len(records) > record_cap:
                    raise ValueError('invalid records')
                if kind == 'sessions' and not self.include_sessions:
                    if records:
                        self.warnings['재집계 세션 미포함 (--no-sessions)'] += len(records)
                    continue
                for record in records:
                    if not isinstance(record, dict) or not re.fullmatch(r'[a-f0-9]{64}', str(record.get('id', ''))):
                        raise ValueError('invalid record')
                    key = record['id']
                    if not isinstance(record.get('origins', []), list) or not isinstance(record.get('topics', []), list):
                        raise ValueError('invalid provenance')
                    origins = [{'root': alias, 'path': imported_origin(o)}
                               for o in record.get('origins', [])[:20] if isinstance(o, dict)]
                    approved_topics = [label for label in record.get('topics', []) if label in TOPICS or label == '미분류']
                    if kind == 'assets':
                        target.setdefault(key, {'id': key, 'kind': record.get('kind') if record.get('kind') in
                            ('skill', 'instruction', 'knowledge', 'memory', 'reference', 'configuration') else 'reference',
                            'title': clean(record.get('title'), 100), 'description': clean(record.get('description')),
                            'topics': approved_topics, 'evidence': 'definition', 'origins': []})['origins'].extend(origins)
                    else:
                        # Exports contain already retained work. A local greeting-only
                        # copy must not erase substantive evidence in a later export.
                        if key in self.session_flags:
                            self.session_flags[key]['ambiguous'] = True
                        item = target.setdefault(key, {'id': key, 'evidence': 'observed_calls', 'origins': [],
                            'user_events': [], 'tool_events': {}, 'topics': [], 'intents': [], 'project_roots': [], 'unmapped_project': False,
                            'work_requests': [], 'workflow_partial': False, 'execution_events': [], 'execution_partial': False})
                        requests = record.get('work_requests', [])
                        if not isinstance(requests, list) or len(requests) > MAX_REQUESTS:
                            raise ValueError('invalid work requests')
                        known_requests = {r['id']: r for r in item.setdefault('work_requests', [])}
                        for request in requests:
                            normalized = sanitize_request(request, clean)
                            previous = known_requests.get(normalized['id'])
                            if previous and previous != normalized:
                                raise ValueError('conflicting work request evidence')
                            if previous is None:
                                item['work_requests'].append(normalized)
                                known_requests[normalized['id']] = normalized
                        if len(item['work_requests']) > MAX_REQUESTS:
                            raise ValueError('merged work request cap')
                        execution_records = record.get('execution_events', [])
                        if 'work_requests' not in record:
                            if execution_records:
                                self.warnings['요청 연결 없는 이전 집계 · 실행 상세 제외'] += 1
                                item['execution_partial'] = True
                            execution_records = []
                        if not isinstance(execution_records, list) or len(execution_records) > MAX_EXECUTIONS:
                            raise ValueError('invalid execution records')
                        # Links must refer to requests in this exported session,
                        # not requests found in a different import or local scan.
                        source_request_ids = {request['id'] for request in requests}
                        normalized_execution = [sanitize_execution(entry, clean, source_request_ids)
                                                for entry in execution_records]
                        item['execution_events'] = merge_executions(item.get('execution_events', []), normalized_execution)
                        item['execution_partial'] = item.get('execution_partial', False) or bool(record.get('execution_partial'))
                        item['workflow_partial'] = item.get('workflow_partial', False) or bool(record.get('workflow_partial'))
                        item['origins'].extend(origins)
                        item['user_events'] = sorted(set(item['user_events']) | valid_hashes(record.get('user_events'), self.limits['session_events']))
                        item['topics'] = sorted(set(item['topics']) | set(approved_topics))
                        project_ids = record.get('project_roots', [])
                        if not isinstance(project_ids, list):
                            raise ValueError('invalid project aliases')
                        item['project_roots'] = sorted(set(item['project_roots']) | {alias + '/' + clean(p, 80) for p in project_ids[:20] if isinstance(p, str)})
                        item['unmapped_project'] = item['unmapped_project'] or bool(record.get('unmapped_project', True))
                        tool_events = record.get('tool_events', {})
                        if not isinstance(tool_events, dict) or len(tool_events) > 500:
                            raise ValueError('invalid tools')
                        for name, hashes in tool_events.items():
                            if re.fullmatch(r'[A-Za-z0-9_.:/-]{1,100}', name):
                                item['tool_events'][name] = sorted(set(item['tool_events'].get(name, [])) | valid_hashes(hashes, self.limits['session_events']))
                        if self.include_intents:
                            if not isinstance(record.get('intents', []), list):
                                raise ValueError('invalid intents')
                            item['intents'] = list(dict.fromkeys(item['intents'] + [clean(s, 160) for s in record.get('intents', [])[:3]]))[:3]
            merged_events = sum(len(s['user_events']) + sum(len(v) for v in s['tool_events'].values()) for s in self.sessions.values())
            merged_execution = sum(len(s.get('execution_events', [])) for s in self.sessions.values())
            if len(self.assets) > self.limits['files'] or len(self.sessions) > self.limits['session_files'] or merged_events > self.limits['session_events'] or merged_execution > self.limits['session_events']:
                raise ValueError('merged record cap')
            self.warnings['재집계 입력의 수집 한도·누락은 원본 보고서도 확인'] += 1
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
            self.assets, self.sessions, self.roots = old_assets, old_sessions, old_roots
            self.session_flags = old_flags
            self.warnings['재집계 파일 형식·크기·접근 오류'] += 1

    def result(self):
        assets, sessions = list(self.assets.values()), []
        skipped = Counter()
        local_kept, local_skipped_files = 0, 0
        for key, record in self.sessions.items():
            flags = self.session_flags.get(key)
            if flags is not None and not flags['meaningful'] and not flags['ambiguous']:
                skipped['greeting_or_thanks_only' if flags['greeting'] else 'context_only' if flags['context'] else 'empty'] += 1
                local_skipped_files += len([o for o in record['origins'] if not o['root'].startswith('import-')])
                continue
            sessions.append(dict(record, topics=normalized_topics(record.get('topics'))))
            local_kept += len([o for o in record['origins'] if not o['root'].startswith('import-')])
        tools = Counter()
        for session in sessions:
            tools.update({name: len(ids) for name, ids in session['tool_events'].items()})
        work = summarize_work(sessions, assets)
        return {'schema_version': 1, 'kind': 'work-context-catalog', 'generated_at': datetime.now(timezone.utc).isoformat(),
            'roots': self.roots, 'assets': assets, 'sessions': sessions,
            'work_analysis': work,
            'summary': {'defined_assets': sum(a['kind'] != 'configuration' for a in assets),
                'configuration_locations': sum(a['kind'] == 'configuration' for a in assets),
                'inventory_records': len(assets), 'observed_sessions': len(sessions), 'tool_calls': sum(tools.values()),
                'execution_details': sum(len(s.get('execution_events', [])) for s in sessions),
                'tools': dict(tools), 'asset_kinds': dict(Counter(a['kind'] for a in assets)),
                'process_workflows': len(work['workflows']), 'deferred_work': len(work['deferred_work']),
                'excluded_work_candidates': sum(work['excluded_candidates'].values()),
                'topic_definitions': dict(Counter(t for a in assets if a['kind'] != 'configuration' for t in a['topics'])),
                'topic_sessions': dict(Counter(t for s in sessions for t in s['topics']))},
            'coverage': {'limits': self.limits, 'bytes_read': self.read_bytes, 'candidate_files': self.file_count,
                'entries_seen': self.entries, 'sessions_requested': self.include_sessions, 'intent_excerpts_requested': self.include_intents,
                'session_scope': self.session_scope, 'modified_since': self.since,
                'auto_session_discovery': self.auto_discovery, 'session_bytes_read': self.session_bytes,
                'session_event_processing_budget_used': self.session_event_count, 'catalog_bytes_read': self.import_bytes,
                'session_scan': dict(self.session_stats, files_kept=local_kept, files_filtered=local_skipped_files,
                    records_kept=len(sessions), records_filtered=sum(skipped.values()),
                    uncertain_records=sum(self.session_flags.get(s['id'], {}).get('ambiguous', False) for s in sessions)),
                'session_skip_reasons': dict(self.session_skips), 'session_filter_reasons': dict(skipped),
                'warnings': dict(self.warnings), 'complete_environment_scan': False,
                'note': '지정 폴더와 확인된 현재 사용자 세션 저장소만 관찰했습니다. PC 전체 탐색이 아니며, 상한·누락은 별도 표시합니다. 정의 발견은 사용·성공 증거가 아니며 분류는 후보입니다.'}}


def valid_hashes(value, cap=200000):
    if not isinstance(value, list) or len(value) > cap:
        raise ValueError('invalid events')
    return {s for s in value if isinstance(s, str) and re.fullmatch(r'[a-f0-9]{64}', s)}


def extract_user_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ' '.join(item.get('text', '') for item in content
                        if isinstance(item, dict) and item.get('type') in ('text', 'input_text')
                        and isinstance(item.get('text'), str))
    return ''


def pure_greeting(text):
    # Only complete combinations of known phrases are excluded. Any remaining
    # work, question or ambiguous approval keeps the entire request.
    normalized = re.sub(r'[\s!.,?~。！…]+', '', text.casefold())
    phrases = {'안녕', '안녕하세요', '안녕하십니까', '반갑습니다', '고마워', '고마워요',
        '고맙습니다', '감사합니다', '감사해요', '수고했어요', '수고하셨습니다', 'hello', 'hi',
        'hey', 'thanks', 'thankyou', 'thankyouverymuch'}
    return bool(re.fullmatch('(?:' + '|'.join(sorted(phrases, key=len, reverse=True)) + ')+', normalized))


def remove_context_blocks(text):
    text = re.sub(r'<(environment_context|permissions instructions|system-reminder|turn_aborted)>[\s\S]*?</\1>', '', text).strip()
    if text.startswith('# AGENTS.md instructions for'):
        # Known context-only message, unless an explicit user-request boundary exists.
        for marker in ('## My request', '## User request', '<user_request>'):
            if marker in text:
                return text.split(marker, 1)[1].strip()
        match = re.fullmatch(r'#[^\n]*\n\s*<INSTRUCTIONS>[\s\S]*?</INSTRUCTIONS>\s*', text)
        return '' if match else text
    return text


def discover_session_roots(collector, environ=None, home=None, *, provider_filter='all', project=None):
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    collector.auto_discovery = True
    for provider, variable, default, children in (
            ('Claude 세션', 'CLAUDE_CONFIG_DIR', home / '.claude', ('projects',)),
            ('Codex 세션', 'CODEX_HOME', home / '.codex', ('sessions', 'archived_sessions'))):
        if (provider_filter == 'claude' or project is not None) and variable != 'CLAUDE_CONFIG_DIR':
            continue
        value = environ.get(variable)
        base = Path(value) if value is not None else default
        # A configured root supersedes that provider's default even if unusable.
        # Never silently inspect another profile after an override is rejected.
        try:
            if not base.is_absolute() or '..' in base.parts or str(base).startswith(('\\\\', '//')) or base == Path(base.anchor) or base == home or base in home.parents:
                raise ValueError('broad or nonlocal configured path')
            no_links(base)
        except (OSError, ValueError):
            collector.warnings[provider + ' 저장소 없음 또는 안전하지 않은 설정 경로'] += 1
            continue
        if project is not None:
            from work_request_history import _key
            # Never scan sibling projects or fall back to the full account on an unknown key.
            key = _key(project)
            if not collector.project_roots or not 1 <= len(key) <= 200:
                collector.warnings['현재 프로젝트의 기록 경로 미확인'] += 1
                return
            collector.add_root(base / 'projects' / key, 'profile', sessions_only=True,
                               provider=provider, project_history=True)
            return
        if variable == 'CLAUDE_CONFIG_DIR' and getattr(collector, 'history', None) is not None:
            collector.history.shared_roots.append(base / 'skills')
        for child in children:
            target = base / child
            if not target.exists():
                collector.warnings[provider + ' 알려진 저장소 없음'] += 1
                continue
            collector.add_root(target, 'profile', sessions_only=True, provider=provider)


def render(report, *, markdown_text=None):
    # Presentation is isolated from collection; importing this module adds no scans.
    return render_report(report, markdown_text=markdown_text)


def installation_base(script=None):
    """Keep personal exports outside the immutable, redistributable skill tree."""
    skill = Path(script or __file__).absolute().parents[1]
    if skill.parent.name == 'skills' and skill.parent.parent.name == 'source':
        skill = skill.parents[2]  # install/source/skills/work-context-catalog
    if skill.parent.name == 'skills':
        config = skill.parent.parent
        personal = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude').absolute()
        if config.name == '.claude' and config != personal:
            return config.parent
        return config
    # Running a loose source copy or an unpacked ZIP has no installed scope.
    return Path.cwd()


def new_destination(value):
    path = Path(value).absolute()
    if path.exists() or path.is_symlink():
        raise ValueError('기존 결과는 덮어쓰지 않습니다. 새 경로를 지정하세요.')
    check_parent(path.parent)
    return path


def check_parent(path):
    for ancestor in (path, *path.parents):
        if ancestor.exists() or ancestor.is_symlink():
            no_links(ancestor)
            if not ancestor.is_dir():
                raise ValueError('결과 경로의 상위 위치가 폴더가 아닙니다.')
            break


def write_products(output, catalog_bytes, report):
    markdown = render_markdown(report)
    page = render(report, markdown_text=markdown)
    output.mkdir(parents=True)
    (output / '업무현황.html').write_text(page, encoding='utf-8', newline='\n')
    (output / '업무자산.md').write_text(markdown, encoding='utf-8', newline='\n')
    if report.get('documents_only'):
        return [title for title, header in [('대조', '## 요청 조건과 구현 대조'),
                ('처리 이력', '## 업무별 분기와 처리 결과'), ('업무 지도', '## 프로젝트별 업무 지도'),
                ('기억과 지식', '### 개인 기억과 업무 지식 후보')] if '\n' + header + '\n' in markdown]
    (output / 'catalog.json').write_bytes(catalog_bytes)
    if 'account_map' in report:
        details = report['account_map']
        actions = {key: details[key] for key in ('projects', 'activities', 'activity_count', 'skills_seen',
                   'focus_activities', 'activity_filtered', 'activity_truncated', 'unassigned_hints',
                   'skills_described', 'session_ids', 'partial', 'omitted') if key in details}
        (output / '업무동작.json').write_text(json.dumps(actions, ensure_ascii=False, indent=2), encoding='utf-8')
        review = {'version': 1, 'review_required': True, 'catalog_sha256': digest(catalog_bytes),
                  'candidates': details['candidates'], 'session_ids': details['session_ids'],
                  'partial': details['partial'], 'omitted': details['omitted']}
        (output / '개인화후보.json').write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding='utf-8')


def review_folder():
    folder = installation_base() / 'work-context-catalog' / 'outputs'
    check_parent(folder)
    folder.mkdir(parents=True, exist_ok=True)
    no_links(folder)
    try:
        with (folder / '.gitignore').open('x', encoding='utf8') as f:
            f.write('*\n')
    except FileExistsError:
        pass
    return folder


def read_bounded(path, cap):
    path = Path(path).absolute()
    no_links(path)
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError('일반 파일을 지정하세요.')
    with path.open('rb') as stream:
        data = stream.read(cap + 1)
    if len(data) > cap:
        raise ValueError('지식 검토 입력의 크기 상한을 넘었습니다.')
    return data


def knowledge_summary(analysis):
    if analysis is None:
        return {}
    workflows = analysis['workflows']
    return {'knowledge_workflows': len(workflows),
            'knowledge_sources': dict(Counter(s['kind'] for w in workflows for s in w['sources'])),
            'knowledge_fields': dict(Counter(name for w in workflows for name, facts in w['facts'].items() if facts)),
            'knowledge_candidates': [{'id': w['id'], 'title': w['title'],
                                      'missing': [name for name, facts in w['facts'].items() if not facts]}
                                     for w in workflows[:12]],
            'knowledge_coverage': analysis.get('coverage', {})}


def focus(argv):
    """Prepare just one local evidence record and a minimal editable draft."""
    from work_knowledge import _read_workflows

    parser = argparse.ArgumentParser(description='지정한 업무 한 건의 근거와 해석 초안을 새 로컬 폴더에 저장합니다.')
    parser.add_argument('--evidence', required=True)
    parser.add_argument('--id', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    try:
        envelope = json.loads(read_bounded(args.evidence, 16 * 1024 * 1024))
        matches = [w for w in _read_workflows(envelope['evidence']) if w['id'] == args.id]
        if len(matches) != 1:
            parser.error('knowledge_candidates에서 확인한 업무 ID 하나를 지정하세요.')
        output = new_destination(args.output)
        output.mkdir(parents=True)
        draft = {'version': 1, 'workflows': [{'id': args.id, 'facts': {}}]}
        for name, obj in [('evidence.json', matches[0]), ('draft.json', draft)]:
            with (output / name).open('x', encoding='utf-8') as file:
                json.dump(obj, file, ensure_ascii=False, indent=2)
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
        parser.error(f'업무 근거와 새 출력 경로를 확인하세요 ({type(exc).__name__}).')
    print(json.dumps({'status': 'created', 'id': args.id, 'source_count': len(matches[0]['sources']),
                      'evidence': str(output / 'evidence.json'), 'draft': str(output / 'draft.json')}, ensure_ascii=False))
    return 0


def refine(argv):
    """Render evidence-backed interpretations from the original local collection."""
    from work_knowledge import analyze, DraftError

    parser = argparse.ArgumentParser(description='같은 실행에서 수집한 업무 근거에 해석 후보를 추가합니다.')
    parser.add_argument('--baseline', required=True, help='첫 실행의 catalog.json')
    parser.add_argument('--evidence', required=True, help='같은 실행의 로컬 근거 파일')
    parser.add_argument('--draft', required=True, help='근거 ID를 인용한 해석 후보 JSON')
    parser.add_argument('--output', required=True, help='새 결과 폴더')
    args = parser.parse_args(argv)
    try:
        output = new_destination(args.output)
        catalog_bytes = read_bounded(args.baseline, LIMITS['catalog_bytes'])
        envelope = json.loads(read_bounded(args.evidence, 16 * 1024 * 1024))
        if not isinstance(envelope, dict) or envelope.get('catalog_sha256') != digest(catalog_bytes):
            raise ValueError('같은 실행의 catalog와 근거 파일을 지정하세요.')
        result = json.loads(catalog_bytes)
        if not isinstance(result, dict) or (result.get('kind'), result.get('schema_version')) != ('work-context-catalog', 1):
            raise ValueError('지원하는 catalog 형식이 아닙니다.')
        draft = json.loads(read_bounded(args.draft, 512 * 1024))
        analysis = analyze(envelope['evidence'], draft)
    except DraftError as exc:
        parser.error(f'지식 초안의 {exc} 위치에서 같은 업무의 근거 ID와 필드 형식을 확인하세요.')
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
        parser.error(f'지식 해석을 반영하지 못했습니다 ({type(exc).__name__}). 동일 실행의 파일과 근거 ID를 확인하세요.')
    write_products(output, catalog_bytes, dict(result, knowledge_analysis=analysis))
    print(json.dumps({'status': 'created', **knowledge_summary(analysis),
                      'report': str(output / '업무현황.html'), 'markdown': str(output / '업무자산.md'),
                      'catalog': str(output / 'catalog.json')}, ensure_ascii=False))
    return 0


def _project_cases(root, collector):
    """Local inventory only. A folder is eligible later only with a request and a recorded sheet."""
    candidates = []
    try:
        with os.scandir(root) as entries:
            for n, entry in enumerate(entries):
                if n >= 512 or len(candidates) >= 24:
                    collector.warnings['업무서 후보 탐색 한도 도달'] += 1
                    break
                if not re.fullmatch(r'\w[\w. -]{0,79}', entry.name) or entry.name.lower() in SKIP_DIRS | {'outputs','work-context-catalog'}:
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    continue
                folder = root / entry.name
                try:
                    no_links(folder)
                    if all((folder / file).is_file() for file in ('업무서.md','trace.csv','result.csv')):
                        candidates.append(folder)
                except (ValueError, OSError):
                    continue
    except OSError:
        collector.warnings['업무서 후보 폴더 접근 불가'] += 1
    return sorted(candidates)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'refine':
        return refine(argv[1:])
    if argv and argv[0] == 'focus':
        return focus(argv[1:])
    if argv and argv[0] == 'name-work':
        from work_naming import resume
        try:
            return resume(argv[1:], review_folder(), read_bounded, new_destination, write_products)
        except (ValueError, OSError) as exc:
            print(json.dumps(dict(status='needs_input', reason=str(exc)[:160]), ensure_ascii=False))
            return 2
    parser = argparse.ArgumentParser(description='업무 자산과 현재 사용자 세션 저장소를 로컬 집계합니다. 대화 원문은 기본 내보내지 않습니다.')
    parser.add_argument('--root', action='append', default=[])
    parser.add_argument('--provider', choices=('claude', 'all'), default='claude',
                        help='자동 탐색은 Claude Code만 사용합니다. all은 Codex 기록도 포함합니다.')
    parser.add_argument('--profile-root', action='append', default=[])
    parser.add_argument('--logic', action='append', default=[], metavar='DIR',
                        help='폴더별 Python과 엑셀 조건 대조. 대화 기준에는 --probe 후 --from-chat')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--probe', action='store_true', help='입력 열과 비교할 분기만 요약하고 종료')
    mode.add_argument('--from-chat', action='store_true', help='현재 모델이 해석한 사용자 조건을 표준입력에서 읽어 대조')
    parser.add_argument('--recent', action='store_true', help='현재 프로젝트의 최근 사용자 요청을 근거로 사용')
    parser.add_argument('--past', action='store_true', help='현재 프로젝트의 이전 요청과 당시 참조한 Python, XLSX를 함께 찾기')
    parser.add_argument('--project', action='store_true', help='현재 프로젝트로 범위를 지정한 경우에만 이 프로젝트의 기록과 파일을 분석')
    parser.add_argument('--with-map', action='store_true', help='--past와 함께 현재 프로젝트 파일 대조와 전체 Claude Code 기록 지도를 한 문서에 저장')
    parser.add_argument('--snapshot', help='이전 요청과 파일을 같은 입력에 연결하는 확인값')
    parser.add_argument('--request-session', help='현재 프로젝트 내 특정 세션의 사용자 요청만 확인')
    parser.add_argument('--pick', action='append', default=[], help='여러 파일 중 선택. 입력번호:파일명')
    parser.add_argument('--tab', action='append', default=[], help='여러 시트 중 선택. 입력번호:시트명')
    parser.add_argument('--case', action='append', default=[], metavar='DIR',
                        help='지정 폴더의 업무서.md, trace.csv, result.csv로 분기와 회차 대조. 폴더마다 한 번 지정')
    parser.add_argument('--recorded-procedures', action='store_true',
                        help='선택한 세션의 업무서.md 읽기 응답에서 판단표 복원. 로그 속 경로는 열지 않음')
    parser.add_argument('--state-root', action='append', default=[])
    parser.add_argument('--catalog', action='append', default=[])
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--include-sessions', dest='include_sessions', action='store_true', help='세션 포함 (기본값·이전 명령 호환)')
    selection.add_argument('--no-sessions', dest='include_sessions', action='store_false', help='세션 읽기와 자동 발견 모두 생략')
    parser.set_defaults(include_sessions=True)
    parser.add_argument('--no-auto-sessions', action='store_true', help='지정한 폴더만 사용; 알려진 프로필도 자동 발견하지 않음')
    parser.add_argument('--session-scope', choices=('account', 'project'),
                        help='기본 account는 현재 프로필 전체입니다. project는 지정한 프로젝트의 세션만 포함합니다.')
    parser.add_argument('--modified-since', type=datetime.fromisoformat, help='지정 날짜 이후 수정된 세션 파일만 열기 (로컬 날짜 YYYY-MM-DD)')
    for option, key in (('files', 'session_files'), ('bytes', 'session_bytes'), ('line-bytes', 'line_bytes'),
                        ('events', 'session_events'), ('entries', 'session_entries')):
        parser.add_argument('--max-session-' + option, type=int, default=LIMITS[key], dest=key)
    parser.add_argument('--max-catalog-bytes', type=int, default=LIMITS['catalog_bytes'], dest='catalog_bytes')
    parser.add_argument('--include-intents', action='store_true')
    parser.add_argument('--review-names', action='store_true', help='같은 프로젝트의 업무 목적과 묶음을 현재 대화 모델이 검토')
    parser.add_argument('--include-json', action='store_true',
                        help='업무 지도에 후처리용 목록, 업무 동작과 개인화 후보 JSON 파일도 저장')
    parser.add_argument('--summary-only', action='store_true', help='기존 분류와 상세 흐름만 생성')
    parser.add_argument('--evidence-out', help='해석용 로컬 근거 파일. 결과 폴더 밖에 새 파일로 저장')
    parser.add_argument('--output', help='새 결과 폴더. 생략하면 설치한 위치 기준 work-context-catalog/outputs에 생성')
    args = parser.parse_args(argv)
    if args.project:
        if args.session_scope == 'account':
            parser.error('--project와 계정 전체 범위를 함께 지정할 수 없습니다.')
        args.past, args.with_map, args.session_scope = True, True, 'project'
    args.session_scope = args.session_scope or 'account'
    chat_configs, past_warnings = None, []
    integrated_map = args.past and args.with_map
    project_map = integrated_map and args.session_scope == 'project'
    if (args.with_map or args.snapshot) and not args.past:
        parser.error('--with-map과 --snapshot은 --past에서만 사용하세요.')
    if args.past:
        if (args.logic or args.pick or args.tab or args.recent or args.request_session or args.probe
                or args.root or args.profile_root or args.state_root or args.catalog or args.summary_only
                or args.no_auto_sessions or not args.include_sessions or args.evidence_out or args.include_json
                or args.recorded_procedures or args.modified_since or args.provider != 'claude'
                or (not project_map and (args.case or args.session_scope == 'project'))
                or bool(args.snapshot) != args.from_chat):
            parser.error('--past의 파일 대조는 현재 프로젝트에 한정합니다. 전체 업무 지도는 --past --with-map, 현재 프로젝트만 분석할 때는 --project를 사용하세요. 대조 시 --from-chat과 --snapshot을 함께 사용하세요.')
        if project_map:
            args.root = [Path.cwd()]
            # The optional case paths are echoed back in a shell command. Keep them
            # project-relative and shell-neutral. Never follow a directory from the log.
            if len(args.case) > 12 or len(set(map(Path, args.case))) != len(args.case):
                parser.error('--case에 서로 다른 폴더를 12개까지 지정하세요.')
            for i, raw in enumerate(args.case):
                name = Path(raw).as_posix()
                if (not re.fullmatch(r'\w[\w.-]*(?:/\w[\w.-]*)*', name)
                        or any(part.endswith('.') for part in name.split('/'))
                        or set(part.lower() for part in name.split('/')) & (SKIP_DIRS | {'work-context-catalog', 'outputs'})):
                    parser.error('--case에는 현재 프로젝트 안의 일반 업무 폴더를 상대 경로로 지정하세요.')
                try:
                    folder = Path.cwd() / name
                    no_links(folder)
                    if not folder.is_dir() or not folder.resolve(strict=True).is_relative_to(Path.cwd()):
                        raise ValueError
                except (OSError, ValueError):
                    parser.error('--case 폴더가 없거나 프로젝트 안의 일반 폴더가 아닙니다.')
                args.case[i] = name
        from work_request import past
        try:
            prepared = past(args)
        except (ValueError, OSError) as exc:
            parser.exit(2, json.dumps(dict(status='needs_input', reason=str(exc)[:150]), ensure_ascii=False)+'\n')
        if prepared is None:
            return 0
        args.logic, chat_configs, past_warnings = prepared
    elif (args.probe or args.from_chat or args.pick or args.tab or args.recent or args.request_session) and not args.logic:
        parser.error('대화 조건 대조에 --logic 업무 폴더가 필요합니다.')
    if (args.recent or args.request_session) and (args.no_auto_sessions or not args.include_sessions):
        parser.error('기록을 읽지 않는 요청에는 --recent 또는 --request-session을 사용하지 마세요.')
    if args.session_scope == 'project' and (len(args.root) != 1 or args.catalog):
        parser.error('프로젝트 세션 범위에는 업무 폴더 하나를 --root로 지정하세요. 기존 catalog 합산은 별도 실행입니다.')
    local_collection = bool(args.root or args.profile_root or args.state_root) or not args.catalog
    automatic = local_collection and args.include_sessions and not args.no_auto_sessions and not args.profile_root and (args.with_map or not (args.case or args.logic))
    account_history = automatic and not (args.root or args.state_root or args.catalog)
    make_map = (account_history or args.session_scope == 'project' or (args.profile_root and not args.catalog)) and args.include_sessions and not args.summary_only
    if args.logic and args.past:
        make_map = True
    elif args.logic:
        if (args.catalog or args.summary_only or args.evidence_out or args.include_json or args.recorded_procedures
                or len(args.logic) > 12 or len({Path(x).absolute() for x in args.logic}) != len(args.logic)):
            parser.error('--logic에는 중복 없이 폴더를 12개까지 지정합니다. 결과는 Markdown과 HTML로만 저장합니다.')
        if (args.probe or args.from_chat or args.recent or args.request_session or args.pick or args.tab
                or any(not (Path(d) / '판단기준.json').is_file() for d in args.logic)):
            from work_request import prepare
            if args.root or args.profile_root or args.state_root:
                parser.error('대화 대조에는 --logic 입력만 사용하세요. 별도 기록 저장소는 함께 수집하지 않습니다.')
            try:
                chat_configs = prepare(args)
            except (ValueError, OSError) as exc:
                parser.exit(2, json.dumps(dict(status='needs_input', reason=str(exc)[:150]), ensure_ascii=False)+'\n')
            if not args.from_chat:
                return 0
        make_map = True
    if args.case:
        if args.catalog or args.summary_only or args.evidence_out or len(args.case) > 12:
            parser.error('--case는 한 번에 12개까지 업무 지도에서 사용합니다. 목록 합산, 요약 전용, 근거 내보내기와는 별도입니다.')
        make_map = True
    if args.recorded_procedures and (not make_map or args.case or not args.include_sessions
                                    or not (args.profile_root or args.session_scope == 'project')):
        parser.error('--recorded-procedures는 지정한 프로필 또는 단일 프로젝트 세션에서만 사용합니다. --case와는 별도입니다.')
    if not any((args.root, args.profile_root, args.state_root, args.catalog, args.case, args.logic)) and not automatic:
        parser.error('읽을 폴더 또는 검토한 catalog.json을 지정하세요.')
    if args.include_intents and not args.include_sessions:
        parser.error('--include-intents와 --no-sessions는 함께 사용할 수 없습니다.')
    collect_knowledge = bool(args.root and args.include_sessions and not args.summary_only and not project_map)
    if args.evidence_out and not collect_knowledge:
        parser.error('--evidence-out은 업무 폴더와 세션을 함께 확인할 때 사용합니다.')
    keys = ('session_files', 'session_bytes', 'line_bytes', 'session_events', 'session_entries', 'catalog_bytes')
    if any(getattr(args, key) <= 0 for key in keys):
        parser.error('수집 상한은 1 이상의 정수로 지정하세요.')
    try:
        base = installation_base()
        output = new_destination(args.output or base / 'work-context-catalog' / 'outputs' /
                                 datetime.now().strftime('run-%Y%m%d-%H%M%S-%f'))
        evidence_path = new_destination(args.evidence_out) if args.evidence_out else None
        if evidence_path and (evidence_path == output or output in evidence_path.parents or evidence_path in output.parents):
            raise ValueError('로컬 해석 근거는 결과 폴더와 별도 위치에 저장하세요.')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    collector = Collector({key: getattr(args, key) for key in keys}, include_sessions=args.include_sessions,
                          include_intents=args.include_intents, collect_knowledge=collect_knowledge,
                          session_scope=args.session_scope, since=args.modified_since.timestamp() if args.modified_since else None,
                          history=make_map)
    if make_map:
        collector.review_names = collector.history.review_names = args.review_names
        if integrated_map:
            from work_request_history import _key
            profile = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
            collector.project_log_root = profile / 'projects' / _key(Path.cwd())
            collector.discover_cases = not args.case
        collector.capture_sheets = bool(args.case or args.recorded_procedures)
        for case in args.case:
            folder = Path(case).absolute()
            if folder in collector.case_refs:
                parser.error('같은 업무 폴더를 두 번 지정했습니다.')
            collector.case_refs[folder] = {}
        for root in args.profile_root:
            collector.history.shared_roots.append(Path(root).absolute() / 'skills')
        skill_roots = args.root if project_map else [base, *args.root, *([Path.cwd()] if account_history else [])]
        for root in skill_roots:
            project = Path(root).absolute()
            collector.history.project_skills[collector.history.directory(str(project))] = project / '.claude' / 'skills'
    for scope, roots in (('project', args.root), ('profile', args.profile_root), ('state', args.state_root)):
        for root in roots:
            collector.add_root(root, scope, sessions_only=(args.session_scope == 'project' and scope == 'profile'),
                               project_history=project_map)
    if automatic:
        if project_map:
            discover_session_roots(collector, provider_filter=args.provider, project=Path.cwd())
        else:
            discover_session_roots(collector, provider_filter=args.provider)
    for path in args.catalog:
        collector.add_catalog(path)
    result = collector.result()
    if automatic:
        result['coverage']['auto_provider'] = args.provider
    # The evidence/refine path needs its original, byte-stable baseline catalog.
    documents_only = make_map and not (args.include_json or args.evidence_out)
    if args.review_names and (not documents_only or args.include_intents or (args.logic and not integrated_map)):
        parser.error('--review-names는 대화 내보내기 없이 HTML과 Markdown 업무 지도를 만들 때 사용하세요.')
    if documents_only:
        result['documents_only'] = True
        catalog_bytes = None
    else:
        catalog_bytes = json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8')
    history_summary = {}
    if make_map:
        details = result['account_map'] = collector.history.build(result)
        aliases = {key: sid for sid, key in details['session_ids'].items()}
        if integrated_map:
            details['history_aliases'] = {prefix: aliases[key] for prefix, key in collector.history_prefixes.items()
                                          if key in aliases}
        if integrated_map and not args.case:
            recorded = {folder for (key, _), (folder, _, _) in collector.sheets.items() if key in aliases}
            eligible = [folder for folder, refs in collector.case_refs.items() if refs and folder in recorded]
            if len(eligible)>12:
                details['partial'] = True
                collector.warnings['기록과 연결된 업무서 12개 초과'] += 1
            args.case = eligible[:12]
            collector.case_refs = {p:collector.case_refs[p] for p in args.case}
        if args.case or args.recorded_procedures:
            cases, errors = [], []
            if collector.warnings.get('기록 속 업무서 24개 초과'):
                errors.append('기록 속 업무서가 24개를 넘어 일부를 대조하지 못했습니다. 세션 범위를 줄이세요.')
            if args.recorded_procedures:
                for (key, _), (_, (title, flow, _hash), line) in collector.sheets.items():
                    if key in aliases:
                        cases.append(dict(title=title, flow=flow, counts={}, requests=[f'{aliases[key]}:L{line}'],
                                          summary=f"판단 {len(flow['decisions'])}개 / 건별 처리 이력 미대조"))
                if not cases:
                    errors.append('선택한 세션에서 온전한 업무서 판단표를 찾지 못했습니다.')
            for i, (folder, refs) in enumerate(collector.case_refs.items(), 1):
                try:
                    case = inspect_case(folder)
                except (ValueError, OSError) as exc:
                    reason = str(exc) if isinstance(exc, ValueError) else '폴더를 읽을 수 없습니다.'
                    errors.append(f'{i}번째 업무 확인 필요 / {reason}')
                    continue
                seen = [(key, sheet[2]) for (key, _), (path, sheet, _) in collector.sheets.items() if path == folder]
                digest_now = case.pop('fingerprint')
                if any(old != digest_now for _, old in seen):
                    errors.append(f'{i}번째 업무의 현재 업무서와 기록 속 업무서가 다릅니다. 당시 버전을 확인하세요.')
                    continue
                case['requests'] = [f'{sid}:L{refs[key]}' for sid, key in details['session_ids'].items() if key in refs][:5]
                case['matched'] = bool(seen)
                # D1 etc. are only meaningful within an input. A common title, file name
                # or decision number cannot establish a match between different folders.
                matching = [j for j, path in enumerate(args.logic, 1) if Path(path).absolute() == folder]
                if len(matching) == 1:
                    case['logic_input'] = matching[0]
                if integrated_map:
                    case['folder'] = folder.relative_to(Path.cwd()).as_posix()
                    case['user_quotes'] = [(f'{aliases[key]}:L{line}', collector.case_quotes[folder,key])
                                           for key,line in refs.items()
                                           if key in aliases and (folder,key) in collector.case_quotes][:3]
                    from work_rule_python import case_source
                    metadata = {}
                    case['source_sites'] = case_source(folder, [d['id'] for d in case['flow']['decisions']], metadata=metadata)
                    case['shape'] = metadata.get('shape','')
                cases.append(case)
            details.update(cases=cases, case_errors=errors, recorded_only=args.recorded_procedures,
                           partial=bool(errors or details['partial']))
        counts = Counter(note['kind'] for note in details['candidates'])
        from work_project_summary import project_summary
        views = [project_summary(project) for project in details['projects']]
        history_summary = {'provider': args.provider if automatic else 'explicit',
            'history_status': 'partial' if details['partial'] else 'ready' if details['session_ids'] else 'empty',
            'projects': details['project_count'], 'memory_candidates': counts['personal-memory'],
            'knowledge_note_candidates': counts['personal-knowledge'], 'map_omitted': details['omitted'],
            'sop_count': sum(bool(work.get('sop')) for project in details['projects'] for work in project['works']),
            'decision_count': sum(len(f['decisions']) for p in details['projects'] for w in p['works'] for f in w.get('flows', [])),
            'activities': details['activity_count'], 'skills_seen': details['skills_seen'],
            'primary_activity_count': len(details['focus_activities']),
            'process_count': sum(len(view['processes']) for view in views),
            'grouped_records': sum(len(view['other']) for view in views),
            'skills_described': details['skills_described'],
            'top_actions': [{k: a[k] for k in ('label', 'count', 'sessions', 'status')}
                            for a in details.get('focus_activities', details['activities'])[:5]]}
        if args.case:
            history_summary.update(case_status='partial' if errors else 'checked', case_count=len(cases),
                                   case_errors=errors, case_requests=sum(bool(c['requests']) for c in cases),
                                   case_decisions=sum(len(c['flow']['decisions']) for c in cases),
                                   trace_decisions=sum(c['decisions'] for c in cases),
                                   trace_rows=sum(c['rows'] for c in cases), trace_retries=sum(c['retries'] for c in cases))
            history_summary['case_versions_matched'] = sum(c['matched'] for c in cases)
        if args.recorded_procedures:
            history_summary.update(recorded_sheets=len(cases), recorded_decisions=sum(len(c['flow']['decisions']) for c in cases))
        if args.case or args.recorded_procedures:
            history_summary['decision_count'] += sum(len(c['flow']['decisions']) for c in cases)
        if args.logic:
            from work_rule_audit import audit
            if integrated_map and details.get('cases'):
                for config in chat_configs or []:
                    config['compare_versions'] = True
            details['logic'], receipt = audit(args.logic, chat_configs)
            if integrated_map:
                from work_decision_view import connect_versions
                connect_versions(details)
            if not (args.root or args.state_root or args.profile_root or args.with_map):
                result['logic_only'] = True
            if chat_configs:
                receipt['basis'] = 'project_user_quotes' if args.past or args.recent or args.request_session else 'chat_interpretation'
            if not args.with_map:
                history_summary = {k: v for k, v in history_summary.items()
                                   if k in ('case_status', 'case_count', 'case_errors', 'trace_decisions', 'trace_rows', 'trace_retries')}
            history_summary.update(receipt)
        if args.past:
            if any(cfg.get('closed_assumptions') for cfg in chat_configs or []):
                history_summary['assumption_history'] = '임시 가정과 종료 근거를 두 보고서에 포함했습니다. 별도 편집 없이 요약만 전달하세요.'
            history_summary.update(linked_inputs=len(args.logic), history_warnings=past_warnings,
                                   implementation_scope='current_project_files')
        if not result.get('logic_only'):
            from work_candidates import enrich_knowledge
            enrich_knowledge(details, collector.history.session_projects)
            history_summary.update(
                knowledge_note_candidates=sum(n['kind'] == 'personal-knowledge' for n in details['candidates']),
                map_omitted=details['omitted'])
        if not documents_only:
            history_summary.update(review_file=str(output / '개인화후보.json'), actions_file=str(output / '업무동작.json'))
    analysis = None
    if collect_knowledge:
        from work_knowledge import analyze

        evidence = collector.knowledge_evidence()
        analysis = analyze(evidence)
        if evidence_path:
            data = {'catalog_sha256': digest(catalog_bytes), 'evidence': evidence}
            payload = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
            if len(payload) > 16 * 1024 * 1024:
                parser.error('해석용 근거의 크기 상한을 넘었습니다. --evidence-out 없이 실행하거나 업무 범위를 줄이세요.')
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            with evidence_path.open('xb') as stream:
                stream.write(payload)
        result['knowledge_analysis'] = analysis
    try:
        if not args.output or args.review_names:
            folder = review_folder()
        if args.review_names:
            from work_naming import prepare
            if prepare(result, output, history_summary, args.session_scope, collector.warnings, folder):
                return 0
        sections = write_products(output, catalog_bytes, result)
        if documents_only or args.logic:
            sizes = [(output / name).stat().st_size for name in ('업무현황.html', '업무자산.md')]
            if not all(sizes):
                parser.error('HTML 또는 Markdown 파일이 비어 있습니다. 저장 위치를 확인하세요.')
            history_summary['saved_bytes'] = dict(html=sizes[0], md=sizes[1])
            if documents_only:
                history_summary['sections'] = sections
                if collector.warnings:
                    history_summary['warnings'] = dict(collector.warnings.most_common(3))
    except ValueError as exc:
        parser.error(str(exc)[:160])
    except OSError as exc:
        parser.error(f'결과 저장 실패 ({exc.strerror}). 쓰기 가능한 새 폴더를 --output으로 지정하세요.')
    if documents_only:
        print(json.dumps({'status': 'created', **history_summary, 'observed_sessions': result['summary']['observed_sessions'],
                          'session_scope': ('project_quotes' if (args.past and not args.with_map) or args.recent or args.request_session else
                                            'none' if args.logic and not (args.with_map or args.root or args.profile_root or args.state_root)
                                            else args.session_scope), 'warning_categories': len(collector.warnings),
                          'report': str(output / '업무현황.html'), 'markdown': str(output / '업무자산.md')},
                         ensure_ascii=False, separators=(',', ':')))
        return 0
    print(json.dumps({'status': 'created', 'defined_assets': result['summary']['defined_assets'],
        'observed_sessions': result['summary']['observed_sessions'], 'warning_categories': len(collector.warnings),
        'topic_definitions': result['summary']['topic_definitions'],
        'topic_sessions': result['summary']['topic_sessions'],
        'process_workflows': result['summary']['process_workflows'],
        'workflow_examples': [] if make_map else [{'title': w.get('asset_title') or w['title'], 'observed_groups': w['occurrences'],
            'steps': [s['target'] + ' · ' + s['operation'] for s in w['steps'][:6]]}
            for w in result['work_analysis']['workflows'][:5]],
        'excluded_work_candidates': result['work_analysis']['excluded_candidates'],
        'session_scope': args.session_scope, 'session_skip_reasons': result['coverage']['session_skip_reasons'],
        'session_scan': result['coverage']['session_scan'],
        'session_filter_reasons': result['coverage']['session_filter_reasons'],
        'asset_examples': [{'title': a['title'], 'description': a['description'][:120], 'kind': a['kind']}
                           for a in result['assets'] if a['kind'] != 'configuration'][:8],
        'examples_are_partial': result['summary']['defined_assets'] > 8,
        **knowledge_summary(analysis), **history_summary,
        'report': str(output / '업무현황.html'), 'markdown': str(output / '업무자산.md'), 'catalog': str(output / 'catalog.json')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
