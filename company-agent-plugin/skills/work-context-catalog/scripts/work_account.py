"""Build a small, source-linked view from the existing one-pass session reader."""
from collections import Counter, defaultdict
import hashlib
import os
import re

from work_candidates import extract_candidates


def _key(value):
    return hashlib.sha256(value.encode('utf-8', 'replace')).hexdigest()


class History:
    """Directory names are grouping hints, never permission to open an old project."""

    def __init__(self):
        self.projects = defaultdict(set)
        self.notes = defaultdict(dict)
        self.dropped = 0
        self.note_count = 0

    @staticmethod
    def directory(cwd):
        if isinstance(cwd, str) and cwd and len(cwd) <= 4096:
            return _key(os.path.normcase(os.path.normpath(cwd)))
        return ''

    @staticmethod
    def collect(pending, row, text, event, line, requests):
        if (row.get('type') != 'user' or row.get('isCompactSummary') or row.get('isSynthetic')
                or row.get('sourceToolAssistantUUID') or row.get('parentToolUseID')
                or row.get('userType') in ('system', 'agent') or row.get('toolUseResult') is not None
                or row.get('isVisibleInTranscriptOnly') or row.get('isSidechain')):
            return
        for kind, sentence in extract_candidates(text):
            pending.append((kind, sentence, event, line, requests[0] if len(requests) == 1 else None))

    def accept(self, session, directories, pending):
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
        session_ids, projects, notes = {}, {}, {}
        for i, session in enumerate(sessions, 1):
            sid = f'S{i:02d}'
            key = session['id']
            session_ids[sid] = key
            dirs = self.projects[key]
            pid = aliases[next(iter(dirs))] if len(dirs) == 1 else 'P00'
            project = projects.setdefault(pid, {'id': pid, 'sessions': 0, 'works': {}})
            project['sessions'] += 1
            works = project['works']
            def group(title):
                entry = works.setdefault(title, {'sessions': set(), 'tools': Counter(), 'notes': set(),
                                                 'sequences': Counter()})
                entry['sessions'].add(sid)
                return entry

            by_request = {}
            notes_here = self.notes.get(key, {}).values()
            note_requests = {n[3] for n in notes_here}
            linked_requests = {call['request_ids'][0] for call in session['execution_events']
                               if len(call['request_ids']) == 1}
            for request in session['work_requests']:
                if request['kind'] != 'work':
                    continue
                # A preference like "결론부터 작성" or a definition containing
                # "재작업 제외" is not evidence of a separate writing/filtering job.
                if request['id'] in note_requests and request['id'] not in linked_requests:
                    continue
                step = request['steps'][0]
                subject = request['subject'] or step['target']
                title = (subject + ' ' + step['operation']).strip()
                entry = by_request[request['id']] = group(title)
                sequence = tuple(s['operation'] for s in request['steps'])
                if len(sequence) > 1:
                    entry['sequences'][sequence] += 1
            fallback = None
            if not by_request:
                fallback = group('선호와 업무 기준' if notes_here and not session['execution_events']
                                 else ' / '.join(session['topics'][:2]) or '업무 미분류')
            for call in session['execution_events']:
                ids = call['request_ids']
                target = by_request.get(ids[0]) if len(ids) == 1 else None
                if not target and not fallback:
                    continue
                tool = call['tool']
                if tool.lower() == 'skill' and re.fullmatch(r'[\w.:-]{1,64}', call['target']):
                    tool = '/' + call['target']
                (target or fallback)['tools'][tool] += 1
            for kind, text, line, request in notes_here:
                identity = (kind, text.rstrip(' .!。'))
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
                rows.append({'id': f'W{num:02d}', 'title': title, 'sessions': len(row['sessions']),
                             'sequence': list(row['sequences'].most_common(1)[0][0]) if row['sequences'] else [],
                             'tools': [name for name, _ in row['tools'].most_common(8)],
                             'evidence': sorted(row['sessions'])[:5],
                             'candidates': sorted(selected[n] for n in row['notes'] if n in selected)})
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
                if work['sequence'] and project['id'] != 'P00':
                    shared[work['title']].append([project['id'], work['id']])
        repeated = [{'title': title, 'links': links[:6], 'count': len(links)}
                    for title, links in sorted(shared.items(), key=lambda p: (-len(p[1]), p[0]))
                    if len(links) > 1][:6]
        return {'projects': visible, 'project_count': len(projects) - int('P00' in projects),
                'repeated': repeated,
                'candidates': items, 'omitted': omitted, 'partial': partial, 'session_ids': session_ids}
