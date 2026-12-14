"""Local, request-scoped decision evidence for the business map."""
import hashlib
import json
import re
import shlex

from work_candidates import extract_candidates
from work_conditions import parse_request
from work_sop import propose


def read_intent(text):
    rules, main = parse_request(text)
    if not rules:
        return text, None
    definitions = [s for kind, s in extract_candidates(main) if kind == 'personal-knowledge']
    for definition in definitions:
        main = main.replace(definition, '')
    return main.strip(' .'), {'rules': rules, 'definitions': definitions}


def action_key(event, args):
    """Compare like-for-like attempts only. Never persist command lines or file names."""
    if not isinstance(args, dict) or event['tool'].lower() == 'skill':
        return ''
    command = args.get('command') or args.get('cmd')
    if command and isinstance(command, str) and len(command) <= 8192:
        try:
            pieces = shlex.split(command, posix=False)
        except ValueError:
            return ''
        if event['operation'] == 'Python 코드 실행' and event['target'] == 'audit.py' and '--output' in pieces:
            pos = pieces.index('--output')
            del pieces[pos:pos+2]
        value = pieces
    elif event['tool'].lower() in ('write', 'edit', 'write_file'):
        value = args.get('file_path') or args.get('path')
    else:
        return ''
    if not value:
        return ''
    return hashlib.sha256(json.dumps([event['tool'], value]).encode()).hexdigest()


def audit_state(content):
    if not isinstance(content, str) or len(content) > 16384:
        return ''
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        return ''
    if (not isinstance(data, dict) or data.get('complete') is not True
            or type(data.get('metrics')) is not int or data['metrics'] < 1):
        return ''
    counts = data.get('counts')
    if not isinstance(counts, dict):
        return ''
    if (data.get('status') == 'mismatch' and type(counts.get('mismatch')) is int
            and 0 < counts['mismatch'] <= data['metrics']):
        return '불일치'
    if (data.get('status') == 'success' and type(counts.get('pass')) is int
            and counts['pass'] == data['metrics'] and not counts.get('mismatch')):
        return '일치'
    return ''


def _attempts(calls, signals, sid):
    """The same task in two sessions does not establish a loop."""
    attempts = {}
    for call in sorted(calls, key=lambda c: c['ordinal']):
        line, key, actions = signals.get(call['id'], (0, '', []))
        if not key or not actions or call.get('request_group_ambiguous'):
            continue
        code = {'returned': '응답 확인', 'error': '오류'}.get(call['status'], '응답 미확인')
        if call['status'] == 'returned':
            line, code = signals.get((call['id'], 'business', 'outcome'), (line, code))
        if key not in attempts and code not in ('불일치', '오류', '일치'):
            continue
        trace = attempts.setdefault(key, {'action': actions[0], 'states': [], 'refs': [], 'count': 0})
        trace['count'] += 1
        if len(trace['states']) < 6:
            trace['states'].append(code)
            trace['refs'].append(f'{sid}:L{line}')
    return [a for a in attempts.values() if a['states'][0] in ('불일치', '일치') or a['count'] > 1][:4]


def remember_route(entry, sources, policy, calls, signals, sid, ref):
    observed = _attempts(calls, signals, sid)
    if not policy and not observed:
        return
    route = dict(policy or {}, observed=observed, ref=ref, actions=[
        {'label': k, 'basis': basis, 'status': status, 'evidence': [where]}
        for k, (basis, status, where) in sources.items() if basis != 'skill'])
    routes = entry.setdefault('routes', [])
    def signature(case):
        return (case.get('rules'), case.get('definitions'),
                [(t['action'], t['states'], t['count']) for t in case['observed']],
                [(a['label'], a['basis'], a['status']) for a in case['actions']])

    current = signature(route)
    for old in routes:
        if signature(old) == current:
            return
    if len(routes) < 4:
        routes.append(route)
    else:
        entry['omitted_routes'] = entry.get('omitted_routes', 0) + 1


def _anchor(steps, text):
    # Place the gate at the operation producing its input, before delivery.
    for trigger, pattern in ((r'검증|비교|대조|점검|일치|차이|오차|통과', r'검증|비교|대조|점검'),
                             (r'계산|집계|분석|률|수율|합계|UPH|TAT', r'계산|집계|분석'),
                             (r'조회|추출|건수|없으면', r'조회|추출'), (r'작성|생성', r'작성|생성')):
        if re.search(trigger, text):
            for i, step in enumerate(steps):
                if re.search(pattern, step['label']):
                    return i
    return next((i for i, s in enumerate(steps) if re.search(r'계산|집계|비교|검증|점검|조회|분석', s['label'])), 0)


def _branch(flow, rule, ref, until=None):
    steps, gates = flow['steps'], flow['decisions']
    condition = rule['condition']
    paths = rule['paths']
    cycle = condition.endswith('때까지')
    index = _anchor(steps, condition)
    start = steps[index]['id']
    finish = steps[index+1]['id'] if index+1 < len(steps) else ('' if flow['omitted'] else 'END')
    limit = (until or rule).get('limit') or rule.get('limit')
    limit_path = next((p for p in (until or rule)['paths'] if p['label'].startswith('초과')), None)
    gate = dict(id=f'D{len(gates)+1}', after=start, condition=condition, paths=[], refs=[ref], basis='요청 조건')
    if condition in ('일치하면', '불일치하면') and steps[index]['label'].endswith('보고서 수치 검증'):
        gate['condition'] = '보고서 수치가 기준과 ' + ('일치하나요?' if condition == '일치하면' else '불일치하나요?')
    gates.append(gate)
    if cycle:
        gate['condition'] += ' 반복'
        gate['paths'].append(dict(label='조건 충족', action='반복 종료', kind='next', target=finish))
    for part in paths:
        if part is limit_path and limit:
            continue
        action, kind = part['action'], part['kind']
        if kind == 'retry' and action == '재검사' and not re.search('검사|검증', steps[index]['label']):
            kind = 'next'  # a separate inspection, not a return to an unrelated calculation
        target = finish
        if kind in ('retry', 'repeat'):
            # The test can follow the comparison, yet the retry may be an earlier query.
            target = steps[_anchor(steps[:index+1], action)]['id'] if re.search(
                '조회|계산|검증|점검|비교|추출|집계|대조|분석', action) else start
            if limit:
                back = target
                target = f'D{len(gates)+1}'
                exhausted = limit_path['action'] if limit_path else '이후 처리 확인 필요'
                stop = bool(re.search(r'종료|중단|중지|정지|stop', exhausted, re.I))
                gates.append(dict(id=target, after=start, condition=f'재시도 한도({limit})에 도달했나요?',
                    basis='요청한 반복 한도', refs=[ref], paths=[
                        dict(label='한도 미만', action=action, kind=kind, target=back),
                        dict(label='한도 소진', action=exhausted, kind='stop' if stop else 'review',
                             target=('END' if stop else 'HOLD') if limit_path else '')]))
                action, kind = '남은 재시도 횟수 확인', 'next'
        elif kind in ('stop', 'review'):
            target = 'END' if re.search(r'종료|중단|중지|정지|stop', action, re.I) else 'HOLD'
        gate['paths'].append(dict(label='조건 미충족' if cycle else part['label'],
                                  action=action, kind=kind, target=target))
    if len(gate['paths']) == 1:
        gate['paths'].append(dict(label='그 외', action='다른 경우의 처리 미확인', kind='review', target=''))
    if cycle or until:
        trigger = (until or rule)['condition']
        flow['knowledge'].append(dict(label='반복 종료 기준', text=trigger +
            ((' / ' + limit if limit else ' / 횟수 한도 미지정') if trigger.endswith('때까지') else ''),
            decision=gate['id'], refs=[ref], basis='사용자 요청'))


def _opposites(first, second):
    a, b = (s.replace(' ', '') for s in (first, second))
    for left, right in (('일치하면', '불일치하면'), ('일치하면', '일치하지않으면'),
                        ('차이가0이면', '차이가있으면'), ('성공하면', '실패하면'), ('있으면', '없으면')):
        if (a, b) in ((left, right), (right, left)):
            return True
        if (b in (left, right) and a.endswith(right if b == left else left)
                and not a.endswith('불일치하면')):
            return True
    return False


def _rules(flow, rules, ref):
    rules = list(rules)
    while rules:
        rule = rules.pop(0)
        if rules and len(rule['paths']) == 1 and len(rules[0]['paths']) == 1:
            if _opposites(rule['condition'], rules[0]['condition']):
                second = rules.pop(0)
                rule = dict(rule, limit=rule.get('limit') or second.get('limit'),
                            paths=[dict(rule['paths'][0], label=rule['condition']),
                                         dict(second['paths'][0], label=second['condition'])])
        until = None
        if (rules and not rule.get('limit') and len(rule['paths']) == 1 and rule['paths'][0]['kind'] == 'retry'
                and re.search('오류|실패|에러', rule['condition']) and len(rules[0]['paths']) == 1
                and (cap := re.fullmatch(r'([1-9]\d{0,2}\s*(?:회|번))\s*실패하면', rules[0]['condition']))):
            # A limit on failures includes the first attempt, not N further retries.
            until = dict(rules.pop(0), limit=cap[1] + ' 실패')
            until['paths'] = [dict(until['paths'][0], label='초과하면')]
        if (not until and rules and rules[0]['condition'].endswith('때까지')
                and any(p['kind'] in ('retry', 'repeat') for p in rule['paths'])
                and ('일치' in rules[0]['condition'] and re.search('일치|차이', rule['condition']))):
            until = rules.pop(0)
        _branch(flow, rule, ref, until)


def _observations(flow, observed):
    steps, gates = flow['steps'], flow['decisions']
    for attempt in observed:
        states = attempt['states']
        facts = ' → '.join(states)
        if attempt['count'] > len(states):
            facts += f" (총 {attempt['count']}회, 앞 {len(states)}회 표시)"
        matches = [s['id'] for s in steps if s['label'].endswith(attempt['action'])]
        start = matches[0] if len(matches) == 1 else None
        test = '일치|차이|오차' if states[0] in ('일치', '불일치') else '오류|에러|실패'
        checks = [d for d in gates if d['after'] == start and re.search(test, d['condition'])]
        gate = checks[0] if len(checks) == 1 else None
        if start and len(states) > 1 and states[0] in ('불일치', '오류') and not checks:
            gate = dict(id=f'D{len(gates)+1}', after=start, condition=f"{states[0]} 응답이 있었나요?",
                        basis='같은 요청에서 관찰', refs=attempt['refs'], paths=[
                            dict(label=states[0], action='같은 대상에 다시 수행', kind='retry', target=start),
                            dict(label='그 외', action='이후 처리 미확인', kind='review', target='')])
            gates.append(gate)
        flow['knowledge'].append(dict(label='실제 응답', text=f"{attempt['action']} / {facts}",
            refs=attempt['refs'], decision=gate['id'] if gate else '', basis='같은 요청의 기록'))


def _case_sop(work, route):
    actions = route['actions']
    draft = propose(dict(work, actions=actions), [a['label'] for a in actions])
    if any(s['action'].endswith('보고서 수치 검증') for s in draft['steps']):
        # The receipt describes the check itself, not a new task after sign-off.
        draft['steps'] = [s for s in draft['steps'] if s['action'] != '지표별 원본 대조']
    draft['evidence'] = list(dict.fromkeys([route['ref'], *draft['evidence']]))[:5]
    return draft


def representative_sop(work, row):
    """Use one actual case for both views, not aggregated states from other cases."""
    routes = row.get('routes')
    if not routes:
        return propose(work, row['example'])
    routes.sort(key=lambda case: (bool(case.get('rules')), bool(case['observed']), len(case['actions'])),
                reverse=True)
    return _case_sop(work, routes[0])


_TERM = re.compile(r'^([가-힣A-Za-z][가-힣A-Za-z0-9 ]{1,18}?)(?:은|는|이란|란|의 정의|=)')


def _mentions(term, text):
    return re.search(r'(?<!\w)' + re.escape(term) + r'(?=\s|[은는이가을를]|$)', text)


def _related_gate(term, flow):
    # A lone decision is not evidence that every term belongs to it.
    if not term:
        return ''
    matches = [d['id'] for d in flow['decisions'] if _mentions(term, d['condition'])]
    if not matches:
        subject = term[:-1] if len(term) >= 3 and term.endswith('량') else term
        steps = {s['id'] for s in flow['steps'] if _mentions(subject, s['label'])}
        matches = [d['id'] for d in flow['decisions'] if d['after'] in steps
                   and re.search('일치|차이|오차', d['condition'])]
    return matches[0] if len(matches) == 1 else ''


def build_routes(work, row, items, project):
    charts = []
    for index, route in enumerate(row.get('routes') or [{}]):
        draft = _case_sop(work, route) if index else work['sop']
        stages = draft['steps']
        steps = [dict(id=f'S{i}', label=step['action'], status=step['status'])
                 for i, step in enumerate(stages[:24], 1)]
        flow = dict(steps=steps, decisions=[], knowledge=[], omitted=len(stages)-len(steps),
                    refs=draft['evidence'])
        _rules(flow, route.get('rules', []), route.get('ref'))
        _observations(flow, route.get('observed', []))
        decisions = flow['decisions']
        direct = route.get('definitions', [])
        facts, terms = [], set()
        for text in direct:
            match = _TERM.match(text)
            term = match[1].strip() if match else ''
            terms.add(term)
            facts.append((text, [route['ref']], '해당 요청의 정의', term, None))
        topic = ' '.join([work['title']] + [d['condition'] for d in decisions])
        for note in items:
            if note['kind'] != 'personal-knowledge' or project == 'P00' or note['projects'] != [project]:
                continue
            match = _TERM.match(note['text'])
            term = match[1].strip() if match else ''
            if term and term not in terms and _mentions(term, topic):
                facts.append((note['text'], note['evidence'], '프로젝트 지식 후보 ' + note['id'], term, note['id']))
        for text, refs, basis, term, candidate in facts[:4]:
            linked = _related_gate(term, flow)
            flow['knowledge'].append(dict(label='관련 기준', text=text, refs=refs, basis=basis, decision=linked))
            if candidate:
                flow['knowledge'][-1]['candidate'] = candidate
        flow['omitted'] += max(0, len(facts)-4)
        if not facts:
            flow['knowledge'].append(dict(label='확인 기준', text=draft['check'], basis='검토 제안', refs=[], decision=''))
        charts.append(flow)
    charts[-1]['omitted'] += row.get('omitted_routes', 0)
    return charts
