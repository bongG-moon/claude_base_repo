"""Build a small, source-linked view from the existing one-pass session reader."""
from collections import Counter, defaultdict
import hashlib
import os
import re

from work_candidates import extract_candidates
from work_actions import add_action, action_rows, title_for
from work_skill_hints import SkillHints
from work_decisions import remember_route, build_routes, representative_sop


def _key(value):
    return hashlib.sha256(value.encode('utf-8', 'replace')).hexdigest()


def _purpose(title, labels, procedure):
    """Use the recorded goal, not the list of tools the user may have installed."""
    if procedure:
        return '업무서 기반 처리'
    if not labels:
        return '기준 관리' if title in ('선호와 업무 기준', '업무 기준 확인', '개인 선호 확인') else '분류 보류'
    if re.search('업무 (?:절차|기록|지도)|요청 조건과 구현|가정 변경|업무 지식', title):
        return '업무 분석과 기준 검토'
    for pattern, group in (
            ('(수치|차이|조건|원본|대상|결과) (검증|비교|대조|판정)|검사|보류|판단', '판단과 검증'),
            ('회의|담당자|일정|후속 업무', '협업과 후속 조치'),
            ('보고서|문서|발표|[Pp][Pp][Tt]|[Hh][Tt][Mm][Ll]', '문서 작성과 갱신'),
            ('조회|검색|추출|집계|분석|전처리|결합|계산|데이터', '자료 처리와 분석'),
            ('자동화|설치|개발|테스트|구현|코드|기능', '개발과 자동화')):
        if re.search(pattern, title):
            return group
    return '기타 요청'


class History:
    """Directory names are grouping hints, never permission to open an old project."""

    def __init__(self):
        self.projects = defaultdict(set)
        self.notes = defaultdict(dict)
        self.session_projects = {}
        self.dropped = 0
        self.note_count = 0
        self.signals = defaultdict(dict)
        self.shared_roots = []
        self.project_skills = {}
        self.resolvers = {}
        self.seen_skills = set()
        self.described = set()

    def resolver(self, directories):
        project = self.project_skills.get(next(iter(directories))) if len(directories) == 1 else None
        if project not in self.resolvers:
            self.resolvers[project] = SkillHints(self.shared_roots + ([project] if project else []))
        return self.resolvers[project]

    @staticmethod
    def directory(cwd):
        if isinstance(cwd, str) and cwd and len(cwd) <= 4096:
            return _key(os.path.normcase(os.path.normpath(cwd)))
        return ''

    @staticmethod
    def human(row):
        return not (row.get('type') != 'user' or row.get('isCompactSummary') or row.get('isSynthetic')
                or row.get('sourceToolAssistantUUID') or row.get('parentToolUseID')
                or row.get('userType') in ('system', 'agent') or row.get('toolUseResult') is not None
                or row.get('isVisibleInTranscriptOnly') or row.get('isSidechain'))

    @staticmethod
    def collect(pending, row, text, event, line, requests):
        if not History.human(row):
            return
        for kind, sentence in extract_candidates(text):
            pending.append((kind, sentence, event, line, requests[0] if len(requests) == 1 else None))

    def accept(self, session, directories, pending, signals):
        for identity, signal in signals.items():
            self.signals[session].setdefault(identity, signal)
        self.projects[session].update(directories)
        for kind, text, event, line, request in pending:
            if self.note_count >= 10000:
                self.dropped += 1
                continue
            key = (kind, text.rstrip(' .!。'), event)
            if key not in self.notes[session]:
                self.notes[session][key] = (kind, text, line, request)
                self.note_count += 1

    def build(self, report):
        sessions = sorted(report['sessions'], key=lambda item: item['id'])
        aliases = {d: f'P{i:02d}' for i, d in enumerate(sorted(
            {next(iter(ds)) for ds in self.projects.values() if len(ds) == 1}), 1)}
        session_ids, projects, notes, activities = {}, {}, {}, {}
        for i, session in enumerate(sessions, 1):
            sid = f'S{i:02d}'
            key = session['id']
            session_ids[sid] = key
            dirs = self.projects[key]
            pid = aliases[next(iter(dirs))] if len(dirs) == 1 else 'P00'
            self.session_projects[sid] = pid
            project = projects.setdefault(pid, {'id': pid, 'sessions': 0, 'works': {}})
            project['sessions'] += 1
            works = project['works']
            signals = self.signals.get(key, {})
            resolver = self.resolver(dirs)

            def group(title):
                entry = works.setdefault(title, {'sessions': set(), 'tools': Counter(), 'notes': set(), 'example': (),
                                                 'sequences': Counter(), 'actions': {}, 'request_count': 0})
                entry['sessions'].add(sid)
                return entry

            by_request = {}
            notes_here = self.notes.get(key, {}).values()
            note_requests = {n[3] for n in notes_here}
            linked = defaultdict(list)
            for event in session['execution_events']:
                ids = event['request_ids']
                if len(ids) == 1:
                    linked[ids[0]].append(event)
                elif not ids:
                    # Unlinked calls never borrow the nearest user request.
                    linked[None].append(event)
            previous = None
            batches = [(r, linked[r['id']]) for r in sorted(session['work_requests'], key=lambda r: r['ordinal'])]
            batches.extend((None, [call]) for call in linked[None])
            for request, calls in batches:
                rid = request['id'] if request else None
                policy = signals.get((rid, 'business', 'policy')) or {}
                if rid in note_requests and not calls and not policy.get('rules'):
                    previous = None
                    continue
                line, skill, requested = signals.get(rid, (0, '', []))
                sheet_title = signals.get((rid, 'sheet-title'))
                if sheet_title:
                    requested = list(dict.fromkeys([sheet_title, *requested]))
                sources = {}
                tools, skills, embedded = Counter(), set(), {}
                def source(number):
                    return f'{sid}:L{number}' if number else sid
                def mark(label, basis, status, number):
                    old = sources.get(label)
                    if old and basis == 'skill':
                        return
                    # Loading a skill does not establish the outcome of its query.
                    if old and old[0] == 'observed' and basis == 'skill_args':
                        return
                    if old and old[0] == basis and basis in ('observed', 'skill_args') and old[1] != status:
                        status = 'mixed'
                    sources[label] = (basis, status, source(number))
                if skill:
                    skills.add(skill)
                if rid not in note_requests or policy.get('rules'):
                    for label in requested:
                        mark(label, 'request', 'requested', line)
                for call in calls:
                    name = call['tool']
                    is_skill = name.lower() == 'skill'
                    if is_skill and re.fullmatch(r'[\w.:-]{1,64}', call['target']):
                        skills.add(call['target'])
                        snapshot = signals.get((call['id'], call['target']))
                        if snapshot:
                            embedded[call['target']] = snapshot
                        name = '/' + call['target']
                    tools[name] += 1
                    number, _, observed = signals.get(call['id'], (0, '', []))
                    status = {'returned': 'result', 'error': 'error'}.get(call['status'], 'invoked')
                    for label in observed:
                        if label in ('회의 후속 업무 정리', '보고서 수치 검증', '보고서 갱신', '실적 변동 기여도 분석'):
                            variants = [k for k in requested if k.endswith(label.removeprefix('실적 '))]
                            if len(variants) == 1:
                                label = variants[0]
                        mark(label, 'skill_args' if is_skill else 'observed', status, number)
                    if not is_skill and status == 'result':
                        result_line, _, details = signals.get((call['id'], 'receipt'), (0, '', []))
                        for label in details:
                            mark(label, 'observed', status, result_line)
                for name in sorted(skills):
                    tools.setdefault('/' + name, 1)
                    self.seen_skills.add(name)
                    snapshot = embedded.get(name) or signals.get((rid, name))
                    hints = snapshot[2] if snapshot else resolver.lookup(name)
                    if hints:
                        self.described.add(name)
                    for label in hints:
                        suffix = label.removeprefix('실적 ') if label == '실적 변동 기여도 분석' else label
                        if any(k.endswith(' ' + suffix) for k in sources):
                            continue
                        mark(label, 'skill', 'possible', snapshot[0] if snapshot else 0)
                if not sources and not skills:
                    if not request or request['kind'] != 'work':
                        previous = None
                        continue
                title = sheet_title or title_for(sources, '업무 대상 미확인')
                # Only an explicit reference joins two turns into one task.
                if previous and request and request.get('result_reference') == 'prior_result' and not request['explicit_switch']:
                    entry = previous
                else:
                    entry = group(title)
                if request:
                    by_request[rid] = entry
                    if sheet_title:
                        entry['procedure'] = True
                    entry['request_count'] += 1
                    sequence = tuple(s['operation'] for s in request['steps'])
                    if len(sequence) > 1:
                        entry['sequences'][sequence] += 1
                entry['tools'].update(tools)
                # Use a single request as a template. Never splice different routes together.
                example = tuple(k for k, v in sources.items() if v[0] != 'skill')
                if request and len(example) > len(entry['example']):
                    entry['example'] = example
                if request and example:
                    remember_route(entry, sources, policy, calls, signals, sid, source(line))
                for label, (basis, status, ref) in sources.items():
                    add_action(entry['actions'], label, basis, status, ref, sid, pid)
                    if basis != 'skill':
                        add_action(activities, label, basis, status, ref, sid, pid)
                previous = entry
            fallback = None
            if not by_request and not linked.get(None):
                fallback = group('선호와 업무 기준' if notes_here and not session['execution_events']
                                 else ' / '.join(session['topics'][:2]) or '업무 미분류')
            for kind, text, line, request in notes_here:
                identity = (kind, text.rstrip(' .!。'), pid if kind == 'personal-knowledge' else '')
                note = notes.setdefault(identity, {'kind': kind, 'text': text, 'evidence': [],
                                                  'count': 0, 'projects': set()})
                note['count'] += 1
                note['projects'].add(pid)
                if len(note['evidence']) < 5:
                    note['evidence'].append(f'{sid}:L{line}')
                # Show co-occurrence only for one unambiguous task in this session.
                single = next(iter(by_request.values())) if len(by_request) == 1 and request else None
                entry = by_request.get(request) or single or fallback or group(
                    '개인 선호 확인' if kind == 'personal-memory' else '업무 기준 확인')
                entry['notes'].add(identity)

        selected, items = {}, []
        omitted = self.dropped
        for kind, prefix in (('personal-memory', 'M'), ('personal-knowledge', 'K')):
            ranked = sorted(((k, v) for k, v in notes.items() if k[0] == kind),
                            key=lambda pair: (-pair[1]['count'], pair[0]))
            omitted += max(0, len(ranked) - 100)
            for number, (identity, note) in enumerate(ranked[:100], 1):
                selected[identity] = f'{prefix}{number:02d}'
                items.append(dict(note, id=selected[identity], projects=sorted(note['projects']),
                                  status='inactive' if prefix == 'M' else 'draft'))

        visible, num = [], 0
        for project in sorted(projects.values(), key=lambda p: (-p['sessions'], p['id'])):
            rows = []
            ranked = sorted(project['works'].items(), key=lambda p: (not p[1]['tools'], -len(p[1]['sessions']), p[0]))
            for title, row in ranked:
                if num >= 400 or len(rows) >= 30:
                    omitted += 1
                    continue
                num += 1
                actions = action_rows(row['actions'])
                omitted += max(0, len(actions) - 24)
                for action in actions[:24]:
                    if action['basis'] != 'skill':
                        links = activities[action['label']]['links']
                        if len(links) < 6:
                            links.append([project['id'], f'W{num:02d}'])
                rows.append({'id': f'W{num:02d}', 'title': title, 'sessions': len(row['sessions']),
                             'purpose': _purpose(title, row['example'], row.get('procedure')),
                             'request_count': row['request_count'], 'actions': actions[:24],
                             'sequence': list(row['sequences'].most_common(1)[0][0]) if row['sequences'] else [],
                             'tools': [name for name, _ in row['tools'].most_common(8)],
                             'evidence': sorted(row['sessions'])[:5],
                             'candidates': sorted(selected[n] for n in row['notes'] if n in selected)})
                draft = representative_sop(rows[-1], row)
                if draft:
                    rows[-1]['sop'] = draft
                    rows[-1]['flows'] = build_routes(rows[-1], row, items, project['id'])
            if rows:
                visible.append(dict(project, works=rows))
        coverage = report['coverage']
        partial = bool(coverage['session_scan'].get('partial_files') or self.dropped
                       or set(coverage['session_skip_reasons']) - {'same_file_already_scanned', 'before_modified_since',
                                                                   'outside_or_mixed_project'}
                       or any(any(w in reason for w in ('상한', '거절', '실패', '저장소 없음', '형식 오류', '충돌'))
                              for reason in coverage['warnings']))
        shared = defaultdict(list)
        for project in visible:
            for work in project['works']:
                if (work['sequence'] or work.get('sop')) and project['id'] != 'P00':
                    shared[work['title']].append([project['id'], work['id']])
        repeated = [{'title': title, 'links': links[:6], 'count': len(links)}
                    for title, links in sorted(shared.items(), key=lambda p: (-len(p[1]), p[0]))
                    if len(links) > 1][:6]
        return {'projects': visible, 'project_count': len(projects) - int('P00' in projects),
                'repeated': repeated, 'activities': action_rows(activities, overview=True)[:30],
                'activity_count': len(activities), 'skills_seen': len(self.seen_skills),
                'skills_described': len(self.described),
                'candidates': items, 'omitted': omitted, 'partial': partial, 'session_ids': session_ids}
