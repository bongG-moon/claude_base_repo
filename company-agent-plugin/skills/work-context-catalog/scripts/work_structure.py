"""Build a bounded workflow from cited native calls and explicit business conditions."""
from __future__ import annotations

from collections import Counter, defaultdict
import re


MAX_RECORDED_STEPS = 18
MAX_DOCUMENTED_STEPS = 12
MAX_BRANCHES = 12
MAX_BRANCH_PATHS = 4
MAX_REFS = 6
DOCUMENTS = {'request', 'skill', 'markdown'}
_LOCATION = re.compile(r'^세션 ([\w-]{1,40}) / JSONL (\d{1,9})행(?: / |$)')
_REPLY = re.compile(r' / 호출 (\d{1,9})행의 응답$')
_TOOL = re.compile(r'[A-Za-z][A-Za-z0-9_.:-]{0,99}\Z')
_CALL_ACTIONS = {
    '파일 내용 읽기', '파일 작성', '파일 수정', '자료·파일 검색', '스킬 불러오기',
    '하위 작업자 호출', '사용자에게 확인 요청', 'Python 코드 실행', '검증 명령 실행',
    '명령 실행', '브라우저 도구 호출', '연결 도구 호출', '도구 호출',
}
_TARGET = re.compile(r'[가-힣A-Za-z0-9 ._():-]{1,100}\Z')
_TABLE = re.compile(r'^(?:테이블|데이터셋|조회 대상):\s*([A-Za-z_][\w$.]{0,62})\s*$', re.M)
_QUERY_NAME = re.compile(r'(?:^|[_.:-])(?:query|select|lookup|querydataset|lookupreceipt)(?:$|[_.:-])', re.I)
_MARKDOWN_PREFIX = re.compile(r'^\s*(?:(?:#{1,6}|[>*+\-①-⑳]|\d{1,2}[.)])\s+)+')
_SENTENCE = re.compile(r'(?<=[.!?。])\s+\b|\s*[;；]\s*')
_ELSE = r'그렇지\s*않은\s*경우(?:에는|에|는)?|그렇지\s*않으면|그\s*외의\s*경우(?:에는|에|는)?|그\s*외(?:에는|에|는)?|아니면|otherwise\b|else\b'
_ELSE_SPLIT = re.compile(rf'(?:[,，]\s*|\s+)(?=(?:{_ELSE})(?:\s|[:,：，]))', re.I)
_ELSE_PATH = re.compile(rf'^(?:{_ELSE})(?:\s*[:,：，]\s*|\s+)(?P<action>.+)$', re.I)
_ANSWER = re.compile(r'^(?P<label>예|네|아니오|아니요|해당|미해당|통과|미통과|yes|no|true|false)\s*[:：→]\s*(?P<action>.+)$', re.I)
_HEADER = re.compile(r'^(?:조건|분기\s*조건|판단\s*조건|decision(?: condition)?|condition)\s*[:：]\s*(?P<condition>.+)$', re.I)
_DECISION_SECTION = re.compile(r'^(?:분기(?:\s*(?:처리|기준|조건))?|조건별\s*처리|판단\s*분기|decision table|branch conditions)$', re.I)
_ARROW_CASE = re.compile(r'^(?P<label>[^→]{2,125}?)\s*(?:→|->|⇒)\s*(?P<action>.+)$')
_ENGLISH = re.compile(r'^if\s+(?P<condition>[^,;]+?)(?:\s+then\s+|\s*,\s*)(?P<action>.+)$', re.I)
_KOREAN = re.compile(
    r'^(?P<condition>[^.!?;:]{2,120}?(?:(?:으면|이면|라면|면)|'
    r'(?:(?:인|일|한|할|하는|된|되는|없는|있을|없을|않은|같은|다른)\s*경우)(?:에는|에|는)?|'
    r'(?:(?:오류|실패|누락|승인|불일치|초과|미달|발생|충족)\s*시)))'
    r'(?:\s*[:,：，→]\s*|\s+)(?P<action>.+)$'
)
_ACTION = re.compile(
    r'제외|검토|확인|집계|처리|조회|분석|검증|추출|작성|기록|전달|재시도|유지|승인|요청|저장|'
    r'누락|추가|비교|분류|보류|반려|제출|정리|계산|사용|전환|생성|중단|종료|수정|건너뛰|남[기겨긴]|'
    r'\b(?:exclude|review|check|validate|aggregate|query|retry|keep|record|report|route|send|count|'
    r'request|approve|reject|save|skip|stop|halt|include|mark|use|continue|hold|flag|return|escalate|'
    r'update|calculate|load|choose|compare|notify|defer)\b', re.I)
_TABLE_CONDITION = {'조건', '분기 조건', '판단 조건', 'condition', 'decision condition'}
_TABLE_YES = {'해당 시', '조건 충족 시', '예', 'yes', 'if true', 'true', '처리', '조치', '대응', '행동', 'action'}
_TABLE_NO = {'그 외', '조건 미충족 시', '아니오', '아니요', 'no', 'otherwise', 'if false', 'false'}


def _document_line(value):
    return _MARKDOWN_PREFIX.sub('', value).replace('**', '').replace('`', '').strip()


def _key(value):
    return ' '.join(_document_line(value).strip(' .。').casefold().split())


def _location(source):
    text = source.get('locator')
    match = _LOCATION.match(text) if isinstance(text, str) else None
    return (match[1], int(match[2])) if match else None


def _reply_location(source):
    location = _location(source)
    match = _REPLY.search(source['locator']) if location else None
    return (location[0], int(match[1])) if location and match else None


def _tool_name(source):
    tool = source.get('tool', '')
    return tool if isinstance(tool, str) and _TOOL.fullmatch(tool) else ''


def _execution_name(source, safe_text):
    tool = safe_text(_tool_name(source), 100)
    raw = source.get('text', '')
    summary = raw.partition('\n')[0]
    operation, _, target = summary.partition(' / ')
    if operation in ('연결 도구 호출', '도구 호출') and _QUERY_NAME.search(tool):
        operation = '데이터 조회'
        table = _TABLE.search(raw)
        if table and not target:
            target = table[1]
    elif operation not in _CALL_ACTIONS - {'연결 도구 호출', '도구 호출'}:
        operation, target = tool or '도구 호출', ''
    operation = operation.replace('자료·파일 검색', '자료와 파일 검색')
    if _TARGET.fullmatch(target):
        operation = f'{operation} - {target}'
    status = source.get('status')
    outcome = {'returned': '응답 수신', 'error': '오류 응답', 'unconfirmed': '응답 미확인'}.get(status) if isinstance(status, str) else None
    return safe_text(f'{operation} ({outcome})' if outcome else operation, 140)


def _recorded_flow(sources, safe_text):
    # A locator ties a result to one call row. Several calls by the same tool on
    # that row are indistinguishable here; do not assign a particular result.
    calls = [source for source in sources if source['kind'] == 'tool_call']
    call_rows = defaultdict(list)
    replies = defaultdict(list)
    for call in calls:
        call_rows[(_location(call), _tool_name(call))].append(call)
    for source in sources:
        if source['kind'] == 'tool_result' and (call_row := _reply_location(source)):
            replies[(call_row, _tool_name(source))].append(source)

    matched = {}
    for key, records in call_rows.items():
        if key[0] and key[1] and len(records) == 1 and len(replies[key]) == 1:
            call, reply = records[0], replies[key][0]
            if reply.get('status') == call.get('status') and _location(reply)[1] > key[0][1]:
                matched[call['id']] = reply

    steps, call_steps = [], {}
    groups = []
    for call in calls:
        location = _location(call)
        if groups and location and location == _location(groups[-1][0]):
            groups[-1].append(call)
        else:
            groups.append([call])
    for n, group in enumerate(groups[:MAX_RECORDED_STEPS], 1):
        key = f's{n}'
        names = [_execution_name(call, safe_text) for call in group[:3]]
        label = ' / '.join(names)
        if len(group) > 1:
            label = f'같은 기록 행의 호출 {len(group)}건 - {label}'
        refs = [call['id'] for call in group]
        refs.extend(matched[call['id']]['id'] for call in group if call['id'] in matched)
        steps.append({'id': key, 'text': safe_text(label, 220), 'refs': refs[:MAX_REFS],
                      'status': 'observed', 'sequence': 'recorded'})
        for call in group:
            call_steps[call['id']] = key

    branches = []
    for prior, following in zip(calls, calls[1:]):
        if len(branches) >= MAX_BRANCHES:
            break
        if not (prior.get('status') == 'error' and (tool := _tool_name(prior)) and tool == _tool_name(following)):
            continue
        start, end = call_steps.get(prior['id']), call_steps.get(following['id'])
        reply = matched.get(prior['id'])
        next_line = _location(following)
        if not (start and end and start != end and reply and next_line):
            continue
        reply_line = _location(reply)
        previous_line = _location(prior)
        if (len(call_rows[(previous_line, tool)]) != 1 or len(call_rows[(next_line, tool)]) != 1
                or reply_line[0] != next_line[0] or reply_line[1] >= next_line[1]):
            continue
        refs = [prior['id'], reply['id'], following['id']]
        if following['id'] in matched:
            refs.append(matched[following['id']]['id'])
        branches.append({'after': start, 'condition': '오류 응답이 기록됨', 'refs': refs[:2], 'status': 'observed',
                         'paths': [{'label': '이후 기록', 'action': f'같은 도구를 다시 호출 - {_execution_name(following, safe_text)}',
                                    'refs': refs, 'status': 'observed', 'target': end}]})
    return steps, branches, len(groups) > MAX_RECORDED_STEPS or any(len(group) > MAX_REFS for group in groups)


def _conditional(segment):
    if not segment or _ELSE_PATH.match(segment):
        return None
    match = _ENGLISH.match(segment) or _KOREAN.match(segment)
    if not match or not _ACTION.search(match['action']):
        return None
    return match['condition'], match['action']


def _documented_steps(sources, facts, safe_text):
    by_source = defaultdict(list)
    for claim in facts.get('procedure', []):
        if claim.get('status') != 'documented':
            continue
        sentence = claim.get('text', '')
        if _conditional(sentence) or _ELSE_PATH.match(sentence) or _ANSWER.match(sentence):
            continue
        for sid in claim.get('refs', [])[:MAX_REFS]:
            by_source[sid].append(claim)
    candidates = [source for source in sources if source['kind'] in DOCUMENTS and by_source[source['id']]]
    if not candidates:
        return [], '', False
    # Keep the ordered procedure from a single document or instruction. Combining
    # unrelated documents into a new sequential procedure would add fake edges.
    selected = max(candidates, key=lambda s: (len(by_source[s['id']]), s['kind'] == 'request', s.get('status') == 'observed'))
    procedures = by_source[selected['id']]
    steps = [{'id': f'd{n}', 'text': safe_text(claim['text'], 180), 'refs': claim['refs'][:MAX_REFS],
              'status': 'documented', 'sequence': 'documented'}
             for n, claim in enumerate(procedures[:MAX_DOCUMENTED_STEPS], 1)
             if safe_text(claim.get('text'), 180)]
    return steps, selected['id'], len(procedures) > MAX_DOCUMENTED_STEPS


def _cells(line):
    if line.startswith('|') and line.endswith('|'):
        return [cell.strip() for cell in line[1:-1].split('|')]
    return []


def _table_columns(cells):
    fields = [_key(cell) for cell in cells]
    indices = [next((n for n, field in enumerate(fields) if field in aliases), None)
               for aliases in (_TABLE_CONDITION, _TABLE_YES, _TABLE_NO)]
    if indices[0] is not None and any(index is not None for index in indices[1:]):
        return indices
    return None


def _documented_branches(source, step_ids, safe_text, visible_lines):
    branches = []
    sid = source['id']
    current = None
    after = ''
    columns = None
    allow_arrow_cases = False

    def branch(condition):
        item = {'after': after, 'condition': safe_text(condition.strip(' ,;:。'), 125),
                'refs': [sid], 'status': 'documented', 'paths': []}
        branches.append(item)
        return item

    def path(item, label, action):
        if not item:
            return
        name = safe_text(label, 120)
        text = safe_text(action.strip(' ,;:。'), 180)
        if not name or not text or text == '-':
            return
        if len(item['paths']) >= MAX_BRANCH_PATHS:
            item['partial'] = True
            return
        item['paths'].append({'label': name, 'action': text, 'refs': [sid], 'status': 'documented'})

    lines = list(visible_lines(source.get('text', '')))
    step_mentions = Counter(_key(line) for line in lines)
    for raw in lines:
        line = _document_line(raw)
        if cells := _cells(line):
            current = None
            allow_arrow_cases = False
            new_columns = _table_columns(cells)
            if new_columns:
                columns = new_columns
            elif columns and all(re.fullmatch(r'[-: ]+', cell) for cell in cells):
                continue
            elif columns and max(n for n in columns if n is not None) < len(cells):
                item = branch(cells[columns[0]])
                for label, index in zip(('조건 충족', '그 외'), columns[1:]):
                    if index is not None:
                        path(item, label, cells[index])
            else:
                columns = None
            continue
        columns = None
        if step := step_ids.get(_key(line)):
            after, current = (step if step_mentions[_key(line)] == 1 else ''), None
            allow_arrow_cases = False
            continue
        if header := _HEADER.match(line):
            current = branch(header['condition'])
            allow_arrow_cases = True
            continue
        if raw.startswith('#') and _DECISION_SECTION.match(line):
            current = branch(line)
            allow_arrow_cases = True
            continue
        if line.endswith('?') and not _conditional(line):
            # A question becomes a decision only if an explicit answer path
            # follows it. An ordinary question cannot produce a path by itself.
            current = branch(line)
            allow_arrow_cases = True
            continue
        if raw.startswith('#'):
            # A new section cannot inherit a procedure position or branch.
            after, current, allow_arrow_cases = '', None, False

        for sentence in _SENTENCE.split(line):
            for segment in _ELSE_SPLIT.split(sentence):
                segment = segment.strip(' .。')
                if not segment:
                    continue
                if alternative := _ELSE_PATH.match(segment):
                    path(current, '그 외', alternative['action'])
                elif answer := _ANSWER.match(segment):
                    path(current, answer['label'], answer['action'])
                elif allow_arrow_cases and current and (marked := _ARROW_CASE.match(segment)) and _ACTION.search(marked['action']):
                    path(current, marked['label'], marked['action'])
                elif parsed := _conditional(segment):
                    condition, action = parsed
                    current = branch(condition)
                    allow_arrow_cases = False
                    path(current, '조건 충족', action)
                else:
                    after, current, allow_arrow_cases = '', None, False
    return [item for item in branches if item['condition'] and item['paths']]


def _merge_branches(branches):
    merged = {}
    for item in branches:
        key = (item['after'], _key(item['condition']), item['status'],
               tuple((path['label'].casefold(), _key(path['action']), path.get('target')) for path in item['paths']))
        if key not in merged:
            merged[key] = item
            continue
        existing = merged[key]
        existing['refs'] = list(dict.fromkeys(existing['refs'] + item['refs']))[:MAX_REFS]
        for left, right in zip(existing['paths'], item['paths']):
            left['refs'] = list(dict.fromkeys(left['refs'] + right['refs']))[:MAX_REFS]
    return list(merged.values())


def build_flow(sources, facts, safe_text, *, visible_lines=None):
    """Return observed and documented paths without inventing control-flow edges."""
    if visible_lines is None:
        from work_knowledge import _visible_lines as visible_lines

    recorded, branches, recorded_partial = _recorded_flow(sources, safe_text)
    documented, primary_source, document_partial = _documented_steps(sources, facts, safe_text)
    anchor_ids = {_key(step['text']): step['id'] for step in documented}
    for source in sources:
        if source['kind'] in DOCUMENTS:
            attached = anchor_ids if source['id'] == primary_source else {}
            branches.extend(_documented_branches(source, attached, safe_text, visible_lines))
    branches = _merge_branches(branches)
    return {'steps': recorded + documented, 'branches': branches[:MAX_BRANCHES],
            'partial': (recorded_partial or document_partial or len(branches) > MAX_BRANCHES
                        or any(item.get('partial') for item in branches))}
