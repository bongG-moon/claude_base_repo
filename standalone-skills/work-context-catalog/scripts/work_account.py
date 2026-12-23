"""Build a small, source-linked view from the existing one-pass session reader."""
from collections import Counter, defaultdict
import hashlib
import os
import re

from work_actions import add_action, action_rows, focus_labels, title_for
from work_skill_hints import SkillHints
from work_decisions import remember_route, build_routes, representative_sop

_OVERVIEW_LIMIT = 30
_DETAIL_LIMIT = 24

# Only repeat a type the user named. A document type is not a work assignment.
_DOCUMENT = r'보고서|리포트|발표자료|슬라이드|회의록|이메일|메일|대시보드|기획서|제안서|PPTX?|답변'
_PREFIX = re.compile(r'^(?:(?:앞으로|다음부터|기본적으로|매번|항상|언제나)(?:는|도)?[,\s]+)+')
_SUBJECT_END = (r'(?:은|는|을|를|에서?(?:는)?|의|마다|로|으로|별로|'
                r'(?:할\s*때|할\s*경우|\s+시)(?:에는|에|는|마다)?)(?:\s|$)')
_SCOPE = re.compile(r'(?<!\w)(' + _DOCUMENT + r'|(?:데이터|자료|코드|문서|보고서|회의록|발표자료|SQL|HTML|PPTX?)'
                    r'\s+(?:작성|조회|집계|분석|검토|검증))' + _SUBJECT_END, re.I)
_PREVIOUS = re.compile(r'^(?:이|그|해당|직전|방금(?:\s+작성한)?)\s+(' + _DOCUMENT
                       + r'|업무|작업|결과물?|산출물)' + _SUBJECT_END, re.I)
_NAMED = re.compile(r'^((?:[\w-]{1,18} ){1,5}?[\w-]{1,18}?)' + _SUBJECT_END)


def _preference_context(text, request, ordered, assigned):
    """A separate preference needs either a specific subject or an explicit turn reference."""
    if not request or re.search(r'다른 (?:업무|작업)|말고|대신|별개로|아니라', text):
        return None, ''
    text = _PREFIX.sub('', text)
    current = [r['ordinal'] for r in ordered if r['id'] == request]
    if len(current) != 1:
        return None, ''
    # The collector assigns 100 ordinals per human turn. A skipped command or
    # split assignment must not silently change what "this report" refers to.
    turn = current[0] // 100
    if previous := _PREVIOUS.match(text):
        prior = [r for r in ordered if r['ordinal'] // 100 == turn - 1]
        if len(prior) != 1:
            return None, ''
        entry = assigned.get(prior[0]['id'])
        noun = previous[1]
        if entry and (noun in ('업무', '작업', '결과', '결과물', '산출물')
                      or noun.casefold() in entry['title'].casefold().split()):
            return entry, '직전 업무 지칭'
    elif named := _NAMED.match(text):
        matches = {}
        for r in ordered:
            if r['ordinal'] // 100 >= turn:
                break
            entry = assigned.get(r['id'])
            if entry and named[1] in (entry['title'], entry['title'].rpartition(' ')[0]):
                matches[entry['title']] = entry
        if len(matches) == 1:
            return next(iter(matches.values())), '업무명 명시'
    return None, ''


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
        self.review_names = False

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
        session_ids, projects, notes, activities, focus, hints_only = {}, {}, {}, {}, {}, {}
        for i, session in enumerate(sessions, 1):
            sid = f'S{i:02d}'
            key = session['id']
            session_ids[sid] = key
            dirs = self.projects[key]
            pid = aliases[next(iter(dirs))] if len(dirs) == 1 else 'P00'
            self.session_projects[sid] = pid
            project = projects.setdefault(pid, {'id': pid, 'works': {}})
            works = project['works']
            signals = self.signals.get(key, {})
            resolver = self.resolver(dirs)

            def group(title, context_key):
                group_key = (title, context_key) if context_key else title
                entry = works.setdefault(group_key, {'title': title, 'sessions': set(), 'tools': Counter(), 'notes': set(), 'example': (),
                                                 'sequences': Counter(), 'actions': {}, 'focus': set(), 'request_count': 0})
                entry['sessions'].add(sid)
                return entry

            by_request = {}
            notes_here = self.notes.get(key, {}).values()
            linked = defaultdict(list)
            for event in session['execution_events']:
                ids = event['request_ids']
                if len(ids) == 1:
                    linked[ids[0]].append(event)
                elif not ids:
                    # Unlinked calls never borrow the nearest user request.
                    linked[None].append(event)
            previous = None
            pending_topic = None
            segment = 0
            ordered = sorted(session['work_requests'], key=lambda r: r['ordinal'])
            batches = [(r, linked[r['id']]) for r in ordered]
            batches.extend((None, [call]) for call in linked[None])
            for request, calls in batches:
                rid = request['id'] if request else None
                policy = signals.get((rid, 'business', 'policy')) or {}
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
                assignment = signals.get((rid, 'business', 'assignment'))
                catalog_call = 'work-context-catalog' in skills or any(
                    c.get('operation') == 'Python 코드 실행' and c.get('target', '').lower() == 'work_catalog.py'
                    for c in calls)
                auxiliary = skill == 'work-context-catalog' or assignment in ('catalog', 'support')
                goal = signals.get((rid, 'goal'), '')
                switched = bool(request and request['explicit_switch'])
                if self.review_names and (switched or sheet_title or catalog_call or skill == 'work-context-catalog'):
                    pending_topic = None
                    segment += 1
                primary = set() if auxiliary else focus_labels(
                    sources, requested, sheet_title=sheet_title, assignment=assignment, catalog_call=catalog_call)
                # Retain observations for audit, but never spend a work slot on a helper,
                # a skill definition, a note anchor or the report generation itself.
                for label, (basis, status, ref) in sources.items():
                    if basis != 'skill':
                        add_action(activities, label, basis, status, ref, sid, pid)
                continuation = (previous and request and request.get('result_reference') == 'prior_result'
                                and not request['explicit_switch'] and not auxiliary and not catalog_call)
                if not primary and not (continuation and sources):
                    # A user can state a topic before giving any actionable instruction.
                    # Carry evidence to the next request only. It is not an extra job.
                    if self.review_names and request and not auxiliary and not catalog_call and goal:
                        if re.match(r'^(?:(?:이번|지금|오늘|우리|이|해당|이번에 할) )?(?:업무|작업|주제|목표|목적|대상|과제) ', goal):
                            pending_topic = (goal, source(line), switched)
                            segment += 1
                        elif pending_topic and len(goal.split()) > 5:
                            pending_topic = None
                    for label, (basis, status, ref) in sources.items():
                        if basis == 'skill' and not auxiliary and len(hints_only) < _DETAIL_LIMIT:
                            add_action(hints_only, label, basis, status, ref, sid, pid)
                    previous = None
                    continue
                if continuation:
                    entry = previous
                else:
                    title = sheet_title or title_for(sources, '업무 대상 미확인')
                    if assignment == 'named' and requested and not sheet_title:
                        title = requested[0]
                    elif len(primary) == 1 and not sheet_title and ' 및 ' in title:
                        # Exporting the same lookup to a file does not rename the lookup.
                        main = next(iter(primary))
                        if title.startswith(main + ' 및 ') and title.endswith((' 저장', ' 내보내기')):
                            title = main
                    context_key = None
                    if self.review_names and not sheet_title:
                        # Pool identical recurring business requests. Keep generic
                        # retries in their own session until their purpose is reviewed.
                        context_key = goal if not segment and goal and len(goal.split()) >= 4 and not re.search(
                            r'다시|재시도|방금|승인|대기|이전|같은|테스트|중단|그대로', goal) else (sid, segment)
                    entry = group(title, context_key)
                if request:
                    by_request[rid] = entry
                    if self.review_names:
                        hints = entry.setdefault('hints', {})
                        if len(hints) < 3:
                            if pending_topic:
                                prior, ref, changed = pending_topic
                                hints.setdefault(('새 업무 ' if changed else '') + '앞선 주제 ' + prior, ref)
                            if len(hints) < 3:
                                hints.setdefault(('새 업무 ' if switched else '') + goal, source(line))
                        pending_topic = None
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
                # A supporting turn can extend a real procedure, but the catalog's
                # own bookkeeping should not generate another workflow.
                if request and example and (primary or policy or entry['focus']):
                    remember_route(entry, sources, policy, calls, signals, sid, source(line))
                entry['focus'].update(primary)
                for label, (basis, status, ref) in sources.items():
                    add_action(entry['actions'], label, basis, status, ref, sid, pid)
                    if label in primary:
                        add_action(focus, label, basis, status, ref, sid, pid)
                previous = entry
            for kind, text, line, request in notes_here:
                identity = (kind, text.rstrip(' .!。'), pid if kind == 'personal-knowledge' else '')
                note = notes.setdefault(identity, {'kind': kind, 'text': text, 'evidence': [],
                                                  'count': 0, 'projects': set()})
                note['count'] += 1
                note['projects'].add(pid)
                if len(note['evidence']) < 5:
                    note['evidence'].append(f'{sid}:L{line}')
                # A session may discuss unrelated rules, even with only one identified job.
                entry = by_request.get(request)
                if kind == 'personal-memory':
                    if scope := _SCOPE.search(text):
                        note['preference_scope'] = scope[1]
                    basis = '같은 요청'
                    if not entry and pid != 'P00':
                        entry, basis = _preference_context(text, request, ordered, by_request)
                    if entry:
                        links = entry.setdefault('preference_basis', {})
                        if basis == '같은 요청' or identity not in links:
                            links[identity] = basis
                if entry:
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
        for project in projects.values():
            project['sessions'] = len({sid for w in project['works'].values() for sid in w['sessions']})
        active_projects = [p for p in projects.values() if p['works']]
        for project in sorted(active_projects, key=lambda p: (-p['sessions'], p['id'])):
            rows = []
            ranked = sorted(project['works'].values(), key=lambda w: (not w['tools'], -len(w['sessions']), w['title']))
            for row in ranked:
                title = row['title']
                if num >= 400 or len(rows) >= 30:
                    omitted += 1
                    continue
                num += 1
                actions = action_rows(row['actions'], limit=_DETAIL_LIMIT)
                omitted += len(row['actions']) - len(actions)
                for action in actions:
                    if action['basis'] != 'skill':
                        label = action['label']
                        for bucket in ((activities, focus) if label in row['focus'] else (activities,)):
                            links = bucket[label]['links']
                            if len(links) < 6:
                                links.append([project['id'], f'W{num:02d}'])
                rows.append({'id': f'W{num:02d}', 'title': title, 'sessions': len(row['sessions']),
                             'has_assignment': bool(row['focus']),
                             'purpose': _purpose(title, row['example'], row.get('procedure')),
                             'request_count': row['request_count'], 'actions': actions,
                             'sequence': list(row['sequences'].most_common(1)[0][0]) if row['sequences'] else [],
                             'tools': [name for name, _ in row['tools'].most_common(8)],
                             'evidence': sorted(row['sessions'])[:5],
                             'candidates': sorted(selected[n] for n in row['notes'] if n in selected)})
                if row.get('preference_basis'):
                    rows[-1]['preference_basis'] = {selected[n]: basis for n, basis in row['preference_basis'].items()
                                                    if n in selected}
                if self.review_names and not row.get('procedure') and project['id'] != 'P00':
                    rows[-1]['_hints'] = row.get('hints', {})
                    rows[-1]['_sessions'] = sorted(row['sessions'])
                draft = representative_sop(rows[-1], row) if row['focus'] or row.get('routes') else None
                if draft:
                    rows[-1]['sop'] = draft
                    rows[-1]['flows'] = build_routes(rows[-1], row, items, project['id'])
                    # Keep the evidence link even when a verified worksheet replaces the generic diagram.
                    related = {note['candidate'] for chart in rows[-1]['flows']
                               for note in chart['knowledge'] if note.get('candidate')}
                    rows[-1]['candidates'] = sorted(related.union(rows[-1]['candidates']))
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
        return {'projects': visible, 'project_count': sum(p['id'] != 'P00' for p in active_projects),
                'unassigned_hints': action_rows(hints_only, limit=_DETAIL_LIMIT),
                'repeated': repeated, 'activities': action_rows(activities, overview=True, limit=_OVERVIEW_LIMIT),
                'focus_activities': action_rows(focus, overview=True, limit=_OVERVIEW_LIMIT),
                'activity_filtered': len(activities) - len(focus),
                'activity_truncated': max(0, len(focus) - _OVERVIEW_LIMIT),
                'activity_count': len(activities), 'skills_seen': len(self.seen_skills),
                'skills_described': len(self.described),
                'candidates': items, 'omitted': omitted, 'partial': partial, 'session_ids': session_ids}
