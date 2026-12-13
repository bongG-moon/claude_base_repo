"""Translate one project's already cited work into independent offline diagrams."""

from collections import Counter


_STATUS = {'observed': '실행 기록', 'documented': '지시 또는 문서', 'proposed': '검토 후보'}
_RULES = {'decision': '판단 기준', 'validation': '검증 기준', 'exception': '예외 처리',
          'method': '업무 방식', 'data': '데이터 해석'}


def _basis(record, sources, decision=False):
    lane = record['status']
    if lane == 'documented':
        kinds = {sources[key][2].get('kind') for key in record['refs'] if isinstance(key, str) and key in sources}
        if kinds == {'request'}:
            return '요청 조건' if decision else '사용자 진술'
        if kinds and kinds <= {'markdown', 'skill'}:
            return '문서 기준'
    return _STATUS[lane]


def _knowledge(domain, sources, lane, decisions):
    for field in ('rules', 'terms'):
        records = domain.get(field)
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict) or record.get('status') != lane or not isinstance(record.get('refs'), list):
                continue
            refs = list(dict.fromkeys(sources[k][0].removeprefix('근거 ') for k in record['refs']
                                      if isinstance(k, str) and k in sources))
            if not refs:
                continue
            if field == 'terms' and record.get('term'):
                label = '용어' if not record.get('conflict') else '용어 (정의 상충)'
                text = record['term'] + ' — ' + (record.get('meaning') or '정의 미확인')
            elif field == 'rules' and record.get('text'):
                label, text = _RULES.get(record.get('kind'), '업무 지식'), record['text']
            else:
                continue
            # A long source may document several independent decisions.
            matches = [d['id'] for d in decisions if d['condition'] in text and set(refs).intersection(d['refs'])]
            yield {'label': label, 'text': text, 'refs': refs, 'basis': _basis(record, sources),
                   'decision': matches[0] if len(matches) == 1 else ''}


def _numbers(refs):
    """Only expose local evidence numbers already resolved by _flow_view."""
    return [label.removeprefix('근거 ') for label, _ in refs]


def _path(path, refs, destinations, after, lane):
    raw = path.get('target')
    # An unresolved or cross-lane destination says nothing about being on hold.
    target = destinations.get(raw, '') if isinstance(raw, str) else ''
    if target in ('', 'HOLD', 'END'):
        kind = 'stop' if target == 'END' else 'review'
    elif lane == 'observed' and any(word in path['action'] for word in ('다시 호출', '재시도')):
        kind = 'retry'
    elif target.startswith('S') and int(target[1:]) <= int(after[1:]):
        kind = 'repeat'
    else:
        kind = 'next'
    return {'label': path.get('label') or '기록된 경로', 'action': path['action'],
            'target': target, 'kind': kind, 'refs': _numbers(refs)}


def project_flows(steps, branches, domain, sources):
    """Use _flow_view's step keys. Leave unplaced branches in the original detail view."""
    charts = []
    for lane, status in _STATUS.items():
        rows = [step for step in steps.values() if step[0]['status'] == lane]
        if not rows:
            continue
        ids = {row['id']: f'S{i}' for i, (row, *_) in enumerate(rows, 1)}
        attached = [(ids[key], row, refs, paths) for key in ids
                    for row, refs, paths in branches.get(key, []) if row.get('status') == lane]
        counts = Counter(row['id'] for _, row, *_ in attached if isinstance(row.get('id'), str))
        destinations = dict(ids)
        for i, (_, row, *_) in enumerate(attached, 1):
            key = row.get('id')
            if isinstance(key, str) and key and counts[key] == 1 and key not in steps:
                destinations[key] = f'D{i}'
        destinations.update(END='END', HOLD='HOLD')
        decisions = []
        for i, (after, row, refs, paths) in enumerate(attached, 1):
            routes = [_path(path, path_refs, destinations, after, lane) for path, path_refs in paths
                      if path.get('status') == lane]
            if not routes:
                routes.append(dict(label='미확인', action='이후 처리 확인 필요', target='', kind='review', refs=[]))
            elif len(routes) == 1 and lane == 'documented':
                routes.append(dict(label='그 외', action='다른 경우의 처리 미확인', target='', kind='review', refs=[]))
            decisions.append({'id': f'D{i}', 'after': after, 'condition': row['condition'],
                              'basis': _basis(row, sources, True),
                              'refs': _numbers(refs), 'paths': routes})
        charts.append({'lane': lane, 'steps': [{'id': ids[r['id']], 'label': r['text'], 'status': status,
                                               'refs': _numbers(refs), 'source_index': index}
                                               for r, refs, index, _ in rows],
                       'decisions': decisions, 'knowledge': list(_knowledge(domain or {}, sources, lane, decisions)),
                       'omitted': 0})
    return charts
