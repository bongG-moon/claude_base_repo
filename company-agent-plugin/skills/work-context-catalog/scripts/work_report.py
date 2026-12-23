"""Offline work-asset report and matching Markdown; no model or network calls.

Only the collector's reduced evidence is rendered here. Requested steps and
observed tool calls remain separate, including when their timestamps overlap.
"""
from __future__ import annotations

import base64
import hashlib
import html
from pathlib import Path
import re

from work_flowchart import FLOW_CSS, flow_html, flow_markdown
from work_project_flow import project_flows
from work_project_summary import project_summary


KINDS = {'skill': '스킬', 'instruction': '업무 지침', 'memory': '기억',
         'knowledge': '지식', 'reference': '참고 문서', 'configuration': '설정 위치'}
STATUS = {'returned': '응답 관찰', 'error': '오류 관찰', 'unconfirmed': '결과 미확인'}
DEFERRED = {
    'no_save_evidence': '자산 저장 근거 없음 · 전체 유형 분류에만 포함',
    'save_failed': '자산 저장 중 오류 관찰',
    'save_unconfirmed': '저장 응답 미확인',
    'ambiguous_save_evidence': '어느 업무를 저장했는지 미확인',
    'single_step': '한 단계만 관찰',
}
PURPOSE_BASES = {
    'invocation_description': '호출에 적힌 목적 · AI가 작성한 설명',
    'code_structure': '코드 구조에서 확인한 처리 · 실행 완료는 별도 확인',
    'target_metadata': '호출 대상·인자에서 확인한 용도',
}
EXCLUDED = {'non_work': '일상 대화로 보이는 요청', 'insufficient': '구체적인 동작 근거가 부족한 요청',
            'unspecified_target': '업무 대상을 특정하지 못한 요청', 'no_step_evidence': '단계 정보가 없는 세션'}
TOOL_EXPLANATIONS = {
    'read': '지정한 파일의 내용을 읽는 호출입니다.',
    'write': '파일을 새로 쓰는 호출입니다. 실제 산출물 내용은 이 보고서에서 검증하지 않았습니다.',
    'edit': '기존 파일 일부를 수정하는 호출입니다.',
    'glob': '파일 이름이나 경로 조건으로 찾는 호출입니다.',
    'grep': '파일 안에서 문자열을 찾는 호출입니다.',
    'skill': '해당 작업 절차를 불러오는 호출입니다. 그 절차의 실행 완료를 뜻하지 않습니다.',
    'agent': '추가 작업자에게 업무를 전달하는 호출입니다. 하위 작업자의 내부 동작은 포함하지 않습니다.',
    'askuserquestion': '사용자에게 선택이나 추가 정보를 요청하는 호출입니다.',
    'toolsearch': '사용할 수 있는 연결 도구를 찾는 호출입니다.',
}
GENERIC_WORDS = {'업무', '자료', '데이터', '결과', '보고서', '파일', '정리', '분석', '만들기',
                 'html', 'csv', 'excel', 'python', 'skill', 'data', 'report', 'workflow'}
FOLLOWUP_LINKS = {
    'prior_request_reference': '앞선 작업을 가리킨 저장 요청으로 연결했습니다.',
    'prior_result_reference': '앞선 결과를 명시한 후속 요청으로 같은 업무에 연결했습니다.',
    'subject_overlap': '앞선 업무의 대상어와 요청 순서가 일치해 저장 요청을 연결했습니다.',
    'unconfirmed': '앞선 업무와의 연결 근거가 부족하거나 업무 전환이 있어 연결하지 않았습니다.',
}
KNOWLEDGE_FIELDS = (
    ('procedure', '업무 절차'),
    ('constraints', '제약과 예외'),
    ('data', '필요 데이터'),
    ('outputs', '산출물과 완료 기준'),
)
KNOWLEDGE_STATUSES = {
    'observed': '실행 기록',
    'documented': '지시 또는 문서',
    'proposed': '해석 후보',
}
KNOWLEDGE_SOURCE_KINDS = {
    'request': '사용자 지시와 정정', 'assistant': 'AI 답변',
    'tool_call': 'Tool 호출', 'tool_result': 'Tool 결과',
    'skill': 'Skill 정의', 'markdown': '업무 Markdown',
}
KNOWLEDGE_SOURCE_ROLES = {'input': '읽은 자료', 'output': '작성 대상', 'guide': '업무 지침'}
KNOWLEDGE_SOURCE_STATUSES = {
    **STATUS, 'observed': '기록에서 확인', 'reference': '현재 파일 참고',
}
KNOWLEDGE_COUNTS = (
    ('scanned_sessions', '확인한 세션'),
    ('tool_results', '연결한 Tool 결과'),
    ('linked_skill_sources', '연결한 Skill'),
    ('linked_document_sources', '연결한 업무 문서'),
    ('unresolved_artifacts', '연결하지 못한 파일'),
    ('partial_workflows', '일부만 확인한 업무'),
    ('flow_branches', '정리한 분기'),
    ('domain_terms', '정리한 용어'),
    ('domain_rules', '정리한 업무 지식'),
)
KNOWLEDGE_LEAD = ('각 후보는 같은 업무에서 확인한 지시, Tool과 MCP, Skill과 업무 문서를 연결한 결과입니다. '
                  '실행 기록, 지시 또는 문서에 적힌 내용, 검토가 필요한 해석을 구분합니다.')
KNOWLEDGE_EMPTY = '해당 항목의 근거를 확인하지 못했습니다.'
FLOW_LANES = {
    'observed': '실제 진행 경로',
    'documented': '지시와 문서에 적힌 경로',
    'proposed': '검토할 경로 후보',
}
DOMAIN_RULE_KINDS = {
    'decision': '판단 기준',
    'validation': '검증 기준',
    'exception': '예외 처리',
    'method': '업무 방식',
    'data': '데이터 해석',
}


def normalized_topics(value):
    """One retained-session topic policy for JSON, HTML and Markdown."""
    labels = value if isinstance(value, (list, tuple)) else []
    return list(dict.fromkeys(label.strip() for label in labels
                              if isinstance(label, str) and label.strip())) or ['미분류']


def _text(value):
    return str(value if value is not None else '')


def esc(value):
    return html.escape(_text(value), quote=True)


def md(value):
    """Escape data as inline Markdown, including active HTML and link syntax."""
    value = html.escape(' '.join(_text(value).split()), quote=False)
    return re.sub(r'([\\`*_{}\[\]()#|>~])', r'\\\1', value)


def anchor(prefix, value):
    value = _text(value)
    if not re.fullmatch(r'[a-f0-9]{8,64}', value):
        value = hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]
    return prefix + '-' + value


def _origins(record):
    return list(dict.fromkeys(_text(o.get('root')) + '/' + _text(o.get('path'))
                            for o in record.get('origins', []) if isinstance(o, dict)))


def _steps(flow):
    return flow.get('steps', [])


def _flow_title(flow):
    return flow.get('asset_title') or flow.get('title', '')


def _input_output(flow):
    steps = _steps(flow)
    inputs = list(dict.fromkeys(_text(s.get('target')) for s in steps if s.get('action') == 'read'))
    outputs = list(dict.fromkeys(_text(s.get('target')) for s in steps if s.get('action') in ('write', 'publish')))
    return inputs, outputs


def _words(value):
    return {w.casefold() for w in re.findall(r'[가-힣A-Za-z0-9]{2,}', _text(value))
            if w.casefold() not in GENERIC_WORDS}


def definition_index(assets):
    """Tokenize each definition once per report, even with thousands of works."""
    return [(asset, _words(_text(asset.get('title')) + ' ' + _text(asset.get('description'))),
             re.sub(r'\s+', '', _text(asset.get('title')) + ' ' + _text(asset.get('description'))).casefold())
            for asset in assets if asset.get('kind') != 'configuration']


def related_definitions(flow, assets, index=None):
    """Lexical candidates, never an asserted rule or an execution dependency."""
    words = _words(flow.get('title', ''))
    for step in _steps(flow):
        words.update(_words(step.get('target', '')))
    matches = []
    subject = re.sub(r'\s+', '', _text(flow.get('title', ''))).casefold()
    for asset, tokens, compact in definition_index(assets) if index is None else index:
        found = sorted(words & tokens)
        if len(subject) >= 4 and subject not in GENERIC_WORDS and subject in compact and not found:
            found = [_text(flow.get('title'))]
        if found:
            matches.append((len(found), asset, found))
    matches.sort(key=lambda item: (-item[0], _text(item[1].get('title')), _text(item[1].get('id'))))
    return [(asset, words) for _, asset, words in matches[:8]]


def _events(episode):
    events = episode.get('execution_events', [])
    return sorted(events, key=lambda e: (e.get('ordinal', 0), _text(e.get('id'))))


def _event_note(event):
    if event.get('request_group_ambiguous') or len(event.get('request_ids', [])) > 1:
        return '같은 요청의 여러 업무가 공유하는 호출 · 단계별 연결 미확인'
    return '요청 이후 같은 대화에서 관찰 · 개별 단계와의 대응은 미확인'


def _status(event):
    return STATUS.get(event.get('status'), STATUS['unconfirmed'])


def _tool_explanation(event):
    name = _text(event.get('tool')).casefold()
    if name in TOOL_EXPLANATIONS:
        return TOOL_EXPLANATIONS[name]
    if name.startswith('mcp__'):
        return '연결된 외부 기능을 호출한 기록입니다. 도구 이름으로만 기능을 구분합니다.'
    if name in ('bash', 'powershell', 'exec_command', 'functions.exec_command'):
        return '로컬 명령 실행 호출입니다. 명령 본문과 인증정보는 내보내지 않습니다.'
    return '기록에 남은 도구 호출입니다. 내부 구현과 실제 업무 성공은 별도 확인이 필요합니다.'


def _known_events(flow):
    found = {}
    for episode in flow.get('episodes', []):
        for event in _events(episode):
            found.setdefault((_text(episode.get('session_id')), _text(event.get('id'))), event)
    return list(found.values())


def _purpose(event):
    """Show the evidence source beside intent; never turn it into an outcome."""
    if event.get('purpose_conflict') is True:
        return ('같은 호출의 목적 설명이 기록마다 달라 확인이 필요합니다.',
                '목적 미확인 · 서로 다른 설명 근거')
    value = event.get('purpose')
    if isinstance(value, dict) and value.get('basis') in PURPOSE_BASES:
        text = value.get('text')
        if isinstance(text, str) and text.strip() and len(text) <= 240:
            return text, PURPOSE_BASES[value['basis']]
    return ('구체적으로 무엇을 처리하려 했는지는 기록에서 확인하지 못했습니다.',
            '목적 미확인 · 도구 이름만으로 추정하지 않음')


def _definition_markdown(asset):
    lines = ['- **' + md(asset.get('title')) + '** · ' + md(KINDS.get(asset.get('kind'), '참고 문서')),
             '  - 정의 내용: ' + md(asset.get('description') or '제목만 확인했습니다. 세부 업무 규칙은 미확인입니다.'),
             '  - 자산 ID: ' + md(asset.get('id'))]
    lines.extend('  - 출처: ' + md(origin) for origin in _origins(asset))
    return lines


def _agent_label(report):
    environments = ' '.join(_text(root.get('environment')) for root in report.get('roots', []))
    claude, codex = 'Claude' in environments, 'Codex' in environments
    return 'Claude Code' if claude and not codex else 'Codex' if codex and not claude else 'Claude Code·Codex'


def _deferred_reason(flow):
    reason = flow.get('selection_reason', 'no_save_evidence')
    return DEFERRED.get(reason, '상세 흐름 선정 근거 미확인')


def _topic_summary(report):
    """Classify every retained session, including sessions not in detailed flows."""
    selected = {sid for f in report.get('work_analysis', {}).get('workflows', [])
                for sid in f.get('session_ids', [])}
    buckets = {}
    for session in report.get('sessions', []):
        for topic in normalized_topics(session.get('topics')):
            row = buckets.setdefault(topic, {'total': 0, 'selected': 0})
            row['total'] += 1
            row['selected'] += session.get('id') in selected
    return sorted(buckets.items(), key=lambda item: (-item[1]['total'], item[0])), selected


def _asset_evidence(flow):
    """Returned persistence calls are selection evidence, never verified files."""
    evidence, seen = [], set()
    for episode in flow.get('episodes', []):
        for event in _events(episode):
            value = event.get('asset_change')
            key = (episode.get('session_id'), event.get('id'))
            if (key in seen or not isinstance(value, dict) or event.get('status') != 'returned'
                    or event.get('asset_change_conflict') or event.get('request_group_ambiguous')
                    or len(event.get('request_ids', [])) != 1):
                continue
            seen.add(key)
            evidence.append((episode.get('session_id'), event, value))
    return evidence


def _knowledge_sources(work, number):
    """Number evidence locally so equal source IDs in different work cards stay distinct."""
    sources = {}
    for source in work.get('sources', []):
        key = source.get('id')
        if key and key not in sources:
            index = len(sources) + 1
            sources[key] = (f'근거 {index}', f'knowledge-source-{number}-{index}', source)
    return sources


def _knowledge_facts(work, field, sources):
    yield from _cited_records(work.get('facts', {}).get(field), 'text', sources)


def _cited_records(records, field, sources):
    if not isinstance(records, list):
        return
    for record in records:
        if not isinstance(record, dict) or not record.get(field) or not isinstance(record.get('refs'), list):
            continue
        keys = dict.fromkeys(key for key in record['refs'] if isinstance(key, str) and key in sources)
        if keys:
            yield record, [sources[key][:2] for key in keys]


def _flow_view(flow, sources, number):
    """Only render connections to cited, uniquely identified steps."""
    lanes = {status: [] for status in FLOW_LANES}
    steps = {}
    for record, refs in _cited_records(flow.get('steps'), 'text', sources):
        key = record.get('id')
        status = record.get('status')
        if not isinstance(key, str) or not key or key in steps or not isinstance(status, str) or status not in lanes:
            continue
        index = len(steps) + 1
        step = (record, refs, index, f'knowledge-step-{number}-{index}')
        steps[key] = step
        lanes[status].append(step)
    branches = {key: [] for key in steps}
    branches[''] = []
    for record, refs in _cited_records(flow.get('branches'), 'condition', sources):
        paths = list(_cited_records(record.get('paths'), 'action', sources))
        after = record.get('after')
        if not isinstance(after, str) or after not in steps:
            after = ''
        branches[after].append((record, refs, paths))
    return lanes, steps, branches


def _markdown_citations(record, refs):
    status = KNOWLEDGE_STATUSES.get(record.get('status'), '검토 필요')
    links = ', '.join(f'[{ref}](#{target})' for ref, target in refs)
    return f'({status}, {links})'


def _flow_destination(path, steps):
    target = path.get('target')
    return steps.get(target) if isinstance(target, str) else None


def _flow_branch_markdown(branch, steps, prefix=''):
    record, refs, paths = branch
    lines = [prefix + '- **분기** ' + md(record['condition']) + ' ' + _markdown_citations(record, refs)]
    for path, path_refs in paths:
        destination = _flow_destination(path, steps)
        next_step = f' → [단계 {destination[2]}](#{destination[3]})' if destination else ''
        label = md(path.get('label') or '경로')
        lines.append(prefix + '  - **' + label + '** → ' + md(path['action'])
                     + next_step + ' ' + _markdown_citations(path, path_refs))
    if not paths:
        lines.append(prefix + '  - 분기 이후의 처리는 미확인입니다.')
    elif len(paths) == 1 and record.get('status') == 'documented':
        lines.append(prefix + '  - 다른 경우의 처리는 미확인입니다.')
    return lines


def _flow_markdown(flow, sources, number, domain=None):
    lanes, steps, branches = _flow_view(flow, sources, number)
    lines = ['#### 업무 흐름도', '']
    if not steps and not branches['']:
        return lines + ['업무 단계나 분기를 뒷받침할 근거가 없습니다.', '']
    charts = project_flows(steps, branches, domain or {}, sources)
    for chart in charts:
        lines += ['**' + FLOW_LANES[chart['lane']] + '**', ''] + flow_markdown(chart)
    if charts:
        lines += ['<details><summary>원문과 근거 대조</summary>', '']
    for status, records in lanes.items():
        if not records:
            continue
        lines += ['**' + FLOW_LANES[status] + '**', '']
        for local, (record, refs, index, target) in enumerate(records, 1):
            lines.append(f'- <a id="{target}"></a> **S{local} / 원문 단계 {index}** {md(record["text"])} '
                         + _markdown_citations(record, refs))
            for branch in branches[record['id']]:
                lines.extend(_flow_branch_markdown(branch, steps, '  '))
        lines.append('')
    if charts:
        lines += ['</details>', '']
    if branches['']:
        lines += ['**흐름상 위치를 확인하지 못한 분기**', '']
        for branch in branches['']:
            lines.extend(_flow_branch_markdown(branch, steps))
        lines.append('')
    if flow.get('partial'):
        lines += ['일부 단계나 분기만 확인했습니다.', '']
    return lines


def _domain_markdown(domain, sources):
    lines = ['#### 업무 용어', '']
    terms = list(_cited_records(domain.get('terms'), 'term', sources))
    for term, refs in terms:
        meaning = md(term.get('meaning') or '정의 미확인')
        context = ' (정의가 서로 달라 적용 범위 확인 필요)' if term.get('conflict') else ''
        lines.append(f'- **{md(term["term"])}** — {meaning}{context} ' + _markdown_citations(term, refs))
    if not terms:
        lines.append('확인된 업무 용어가 없습니다.')
    lines += ['', '#### 재사용할 업무 지식', '']
    rules = list(_cited_records(domain.get('rules'), 'text', sources))
    for rule, refs in rules:
        kind = DOMAIN_RULE_KINDS.get(rule.get('kind'), '업무 지식')
        lines.append(f'- **{kind}** {md(rule["text"])} ' + _markdown_citations(rule, refs))
    if not rules:
        lines.append('확인된 업무 지식이 없습니다.')
    return lines + ['']


def _knowledge_source_details(source):
    kind = source.get('kind')
    tool = source.get('tool')
    label = KNOWLEDGE_SOURCE_KINDS.get(kind, '참고 기록')
    if kind in ('tool_call', 'tool_result') and _text(tool).casefold().startswith('mcp__'):
        label = 'MCP 호출' if kind == 'tool_call' else 'MCP 결과'
    title = source.get('label')
    details = [title] if title and title != tool else []
    if tool:
        details.append(tool)
    role = KNOWLEDGE_SOURCE_ROLES.get(source.get('role')) if kind in ('skill', 'markdown') else None
    for value in (role, KNOWLEDGE_SOURCE_STATUSES.get(source.get('status')), source.get('locator')):
        if value:
            details.append(value)
    return label, details


def _session_prefix_index(sessions):
    index = {}
    for session in sessions:
        sid = _text(session.get('id'))
        if re.fullmatch(r'[a-f0-9]{64}', sid):
            prefix = sid[:12]
            prior = index.setdefault(prefix, sid)
            if prior != sid:
                index[prefix] = None
    return index


def _knowledge_session_id(source, session_index):
    locator = _text(source.get('locator'))
    match = re.match(r'^세션 ([a-f0-9]{12})(?= /|$)', locator)
    return session_index.get(match[1]) if match else None


def _knowledge_counts(analysis):
    coverage = analysis.get('coverage', {})
    return [f'{label} {coverage[key]}개' for key, label in KNOWLEDGE_COUNTS
            if type(coverage.get(key)) is int and coverage[key] >= 0]


def _knowledge_markdown(analysis, sessions):
    lines = ['## 업무 지식 후보', '', KNOWLEDGE_LEAD, '']
    counts = _knowledge_counts(analysis)
    if counts:
        lines += ['- 확인 범위: ' + ', '.join(counts), '']
    if not analysis.get('workflows'):
        return lines + ['연결한 업무 지식 후보가 없습니다. 수집 범위와 누락을 확인하세요.', '']
    session_index = _session_prefix_index(sessions)
    for number, work in enumerate(analysis['workflows'], 1):
        lines += ['### ' + md(work.get('title') or '업무 이름 미확인'), '']
        sources = _knowledge_sources(work, number)
        flow = work.get('flow')
        if isinstance(flow, dict):
            lines.extend(_flow_markdown(flow, sources, number, work.get('domain_knowledge')))
        for field, label in KNOWLEDGE_FIELDS:
            lines += ['#### ' + label, '']
            facts = list(_knowledge_facts(work, field, sources))
            for index, (fact, refs) in enumerate(facts, 1):
                marker = f'{index}.' if field == 'procedure' else '-'
                lines.append(f'{marker} {md(fact["text"])} ' + _markdown_citations(fact, refs))
            if not facts:
                lines.append('미확인. ' + KNOWLEDGE_EMPTY)
            lines.append('')
        domain = work.get('domain_knowledge')
        if isinstance(domain, dict):
            lines.extend(_domain_markdown(domain, sources))
        if work.get('gaps'):
            lines += ['#### 추가 확인이 필요한 내용', '']
            lines += ['- ' + md(gap) for gap in work['gaps']] + ['']
        if sources:
            lines += ['#### 근거 목록', '']
            for ref, target, source in sources.values():
                kind, details = _knowledge_source_details(source)
                session_id = _knowledge_session_id(source, session_index)
                display = ' / '.join(md(value) for value in details)
                if session_id:
                    display += ' / [세션 파일 위치](#' + anchor('session', session_id) + ')'
                lines.append(f'- <a id="{target}"></a> **{ref}** {kind}'
                             + (' / ' + display if display else ''))
            lines.append('')
    return lines


def _save_summary(records):
    names = list(dict.fromkeys(KINDS.get(change.get('kind'), '자료') + ' ‘'
                               + _text(change.get('target') or event.get('target') or '이름 미확인') + '’'
                               for _, event, change in records))
    if not names:
        return '이전 기록에서 저장 대상의 세부 정보를 찾지 못했습니다.'
    preview = ', '.join(names[:2]) + (f' 외 {len(names)-2}개' if len(names) > 2 else '')
    return '저장 요청을 확인한 대상은 ' + preview + '입니다.'


def _save_groups(records):
    """Compress repeated responses without conflating sessions, targets or operations."""
    groups = {}
    for sid, event, value in records:
        target = value.get('target') or event.get('target')
        # Unknown targets cannot be identified by their common fallback label.
        key = (sid, value.get('kind'), value.get('operation'), target, None if target else event.get('id'))
        groups.setdefault(key, []).append(_text(event.get('id')))
    for (sid, kind, _, target, _), calls in groups.items():
        yield sid, KINDS.get(kind, '자산'), target or '대상 이름 미수집', calls


def _workflow_markdown(flow, assets, sessions, definitions_index=None, actor='Claude Code·Codex'):
    sid_map = {s.get('id'): s for s in sessions}
    inputs, outputs = _input_output(flow)
    records = _asset_evidence(flow)
    lines = ['## ' + md(_flow_title(flow)), '', md(_save_summary(records)), '',
             '- 업무 ID: ' + md(flow.get('id')),
             '- 자산 상태: 기록 기반 후보 · 업무 담당자 검토 전',
             '- 관찰 묶음: ' + str(flow.get('occurrences', len(flow.get('episodes', []))))
             + '회 · 완료 횟수나 근무 시간이 아닙니다.',
             '- 관찰한 업무 대상: ' + md(flow.get('title')),
             '- 요청된 입력 자료: ' + (' / '.join(md(v) for v in inputs) or '읽기 대상이 명시되지 않아 미확인'),
             '- 요청된 결과물: ' + (' / '.join(md(v) for v in outputs) or '결과물 형태가 명시되지 않아 미확인'),
             '- 실제 결과물 완성·정확성: 미검증', '', f'<details><summary>이 업무를 선정한 근거 {len(records)}건</summary>', '']
    for sid, kind, target, calls in _save_groups(records):
        lines.append(f'- {md(kind)} {md(target)} / 응답 {len(calls)}회 / 세션 {md(sid)}')
        lines.extend(['', '  <details><summary>호출 번호</summary>', '', '  ' + ', '.join(map(md, calls)), '', '  </details>', ''])
    lines += ['', '저장 호출의 응답을 관찰한 업무입니다. 현재 파일의 존재·내용이나 저장 성공을 추가 확인한 것은 아닙니다.',
              '', '</details>', '', '### 요청에서 확인한 처리 순서', '']
    for i, step in enumerate(_steps(flow), 1):
        lines.append(str(i) + '. ' + md(step.get('target')) + ' — ' + md(step.get('operation'))
                     + ' (요청 근거 ' + md(_text(step.get('request_id'))[:12]) + ')')
        if step.get('followup_link') in FOLLOWUP_LINKS:
            lines.append('   ' + FOLLOWUP_LINKS[step['followup_link']])
    lines += ['', '요청의 순서를 정리했습니다. 실제 실행 순서나 계산 의존성이 검증됐다는 뜻은 아닙니다.', '',
              '### ' + actor + '가 실제 호출한 동작', '',
              '응답 관찰은 도구 응답이 돌아왔다는 뜻입니다. 업무 성공을 의미하지 않습니다. '
              '명령·쿼리 본문, 도구 결과 본문, 이미지, 생각 과정은 포함하지 않습니다.', '']
    for index, episode in enumerate(flow.get('episodes', []), 1):
        session_id = episode.get('session_id', '')
        lines += ['#### 관찰 묶음 ' + str(index), '',
                  '- 묶음 ID: ' + md(episode.get('id')),
                  '- 세션 ID: ' + md(session_id),
                  '- 요청 ID: ' + ', '.join(md(r) for r in episode.get('request_ids', []))]
        for origin in _origins(sid_map.get(session_id, {})):
            lines.append('- 세션 출처: ' + md(origin))
        events = _events(episode)
        if events:
            lines += ['', '| 순서 | 하려던 일·처리 설명 | 설명 근거 | 관찰한 동작 · 도구 | 대상 | 결과 상태 | 호출 근거 |',
                      '| --- | --- | --- | --- | --- | --- | --- |']
            for event in events:
                purpose, basis = _purpose(event)
                lines.append('| ' + str(event.get('ordinal', 0)) + ' | '
                    + md(purpose) + ' | ' + md(basis) + ' | '
                    + md(event.get('operation')) + ' · ' + md(event.get('tool')) + ' | '
                    + md(event.get('target') or '대상 정보 미수집') + ' | ' + _status(event) + ' | '
                    + md(event.get('id')) + ' |')
            lines += ['', '호출은 해당 요청 이후의 기록과 연결했습니다. 각 요청 단계에 어떤 호출이 해당하는지는 자동 단정하지 않습니다. '
                      '처리 설명은 호출에 적힌 목적이나 코드·인자에서 확인한 범위입니다. 코드를 실행하거나 결과를 검증한 설명이 아닙니다.']
            for event in events:
                if event.get('request_group_ambiguous') or len(event.get('request_ids', [])) > 1:
                    lines += ['', '공유 호출 ' + md(event.get('id')) + ': ' + _event_note(event) + '.']
        else:
            lines += ['', '이 묶음에 연결할 실행 상세 근거가 없습니다. 이전 내보내기이거나 연결·수집 범위가 부족할 수 있습니다. 미실행으로 단정하지 않습니다.']
        if episode.get('execution_partial') or episode.get('partial'):
            lines += ['', '일부 기록만 확인했습니다. 목록 밖의 동작·결과는 미확인입니다.']
        lines.append('')
    lines += ['### 다른 진행 방식과 예외', '']
    sequences = {}
    for episode in flow.get('episodes', []):
        sequence = ' → '.join(_text(s.get('target')) + ' · ' + _text(s.get('operation')) for s in episode.get('steps', []))
        sequences.setdefault(sequence, []).append(_text(episode.get('session_id')))
    for index, (sequence, ids) in enumerate(sequences.items(), 1):
        lines.append('- 방식 ' + str(index) + ': ' + md(sequence))
        lines.append('  - 출처 세션: ' + ', '.join(md(v) for v in dict.fromkeys(ids)))
    errors = [e for e in _known_events(flow) if e.get('status') == 'error']
    if errors:
        for event in errors:
            lines.append('- 오류 관찰: ' + md(event.get('operation')) + ' · ' + md(event.get('tool'))
                         + ' / 근거 ' + md(event.get('id')) + '. 오류 원문과 원인은 미수집입니다.')
    if flow.get('failure_mentioned'):
        lines.append('- 사용자 요청에 오류·실패 언급이 있습니다. 실제 원인과 해결 여부는 미확인입니다.')
    if not errors and not flow.get('failure_mentioned'):
        lines.append('- 확인한 기록에 오류 근거가 없습니다. 전체 업무가 성공했다는 뜻은 아닙니다.')
    if flow.get('partial'):
        lines.append('- 요청·실행 목록에 일부 누락 가능성이 있습니다.')
    lines += ['', '### 연결해 볼 업무 지식·도메인 후보', '',
              '업무 대상과 문서 제목·설명의 단어가 겹친 후보입니다. 실제로 이 업무에 적용한 기준이나 검증된 도메인 규칙은 아닙니다.', '']
    candidates = related_definitions(flow, assets, definitions_index)
    if candidates:
        for asset, words in candidates:
            lines += _definition_markdown(asset)
            lines.append('  - 연결 근거 단어: ' + ', '.join(md(w) for w in words))
    else:
        lines.append('직접 연결할 정의를 찾지 못했습니다. 해당 업무의 용어·판정 기준을 새로 추정하지 않습니다.')
    lines += ['', '### 재사용 전에 사람이 확인할 내용', '',
              '- 입력 자료의 필수 열·범위와 실제 결과물 위치·정확성을 확인합니다.',
              '- 요청 순서와 실제 도구 호출을 비교해 업무 규칙·분기·예외를 확정합니다.',
              '- 위 지식 후보 중 실제 사용한 기준만 채택하고 출처를 유지합니다.',
              '- 이 문서는 재사용할 절차의 초안입니다. 실행 가능한 스킬이나 공식 규정으로 자동 등록하지 않습니다.', '']
    return lines


def _map_index(data, sessions):
    # Only a supplied alias that resolves to a collected session may become a link.
    known = {s.get('id') for s in sessions}
    sources = {key: sid for key, sid in data.get('session_ids', {}).items() if sid in known}
    candidates = {c['id']: c for c in data.get('candidates', [])}
    backlinks = {key: [] for key in candidates}
    for project in data.get('projects', []):
        for work in project['works']:
            for key in work.get('candidates', []):
                if key in candidates:
                    backlinks[key].append((project['id'], work))
    return sources, candidates, backlinks


def _map_refs(record, sources, *, markdown=False):
    refs = []
    for ref in record.get('evidence', []):
        sid = sources.get(_text(ref).partition(':')[0])
        if markdown:
            refs.append('[' + md(ref) + '](#' + anchor('session', sid) + ')' if sid else md(ref))
        else:
            refs.append(_source_link(sid, ref) if sid else esc(ref))
    return ', '.join(refs) or '출처 미확인'


def _candidate_kind(candidate):
    return '개인 선호' if candidate.get('kind') == 'personal-memory' else '업무 지식'


NOTE_GUIDE = {
    '개인 선호': ('보고 순서나 자주 쓰는 표현처럼 내가 일하는 방식입니다. 어떤 업무에서 나온 요청인지 확인할 수 있습니다.',
              '예시  “주간 보고서는 결론부터 보여 줘.” 이때의 선호를 다른 업무에 일괄 적용하지 않습니다.'),
    '업무 지식': ('대화와 연결된 업무 자료에서 다음에도 쓸 수 있는 용어 정의, 계산식, 판단 기준과 예외를 찾습니다.',
              '예시  “출고율은 완료 건수를 요청 건수로 나눠 계산하고, 취소 건은 양쪽에서 제외한다.” '
              '후보는 보고서에만 표시하고, 저장을 요청한 항목만 출처와 함께 지식 문서에 남깁니다.'),
}
SAVE_GUIDE = ('과거 대화에서 스킬, 개인 선호, 업무 지식을 만들거나 수정한 도구의 응답을 모았습니다. '
              '스킬을 실행하거나 일반 보고서만 저장한 일은 프로젝트별 업무에서 확인하세요.',
              '예시  주간 정산 절차를 스킬로 만들거나 출고율 계산법을 지식으로 저장한 경우입니다. '
              '당시의 저장 응답과 현재 폴더에서 발견한 파일은 따로 표시합니다.')


def _preference_origin(key, candidate, links, *, markdown=False):
    """Link only when the collector found a corresponding request, never by proximity alone."""
    fmt = md if markdown else esc
    rows = []
    for pid, work in links:
        target = anchor('map-work', _text(pid) + '/' + _text(work['id']))
        label = fmt(pid) + ' / ' + fmt(work['title'])
        link = f'[{label}](#{target})' if markdown else f'<a href="#{target}">{label}</a>'
        basis = work.get('preference_basis', {}).get(key)
        rows.append(link + (' (' + fmt(basis) + ')' if basis else ''))
    if not rows:
        rows.append('업무 미확인')
    if not links and candidate.get('preference_scope'):
        rows.append('명시한 범위 / ' + fmt(candidate['preference_scope']))
    if markdown:
        return '  - **선호가 나온 업무** ' + ', '.join(rows)
    return ('<div class="preference-origin"><b>선호가 나온 업무</b>'
            + ''.join('<span>' + line + '</span>' for line in rows) + '</div>')


def _note_index(data, candidates):
    """Only explicit, valid source IDs can link a note to a case or audited decision."""
    from work_decision_view import _groups
    groups, sources, reverse = {}, {}, {}
    cases = data.get('cases', [])
    audited = {r['input']: _groups(r) for r in data.get('logic', [])}
    for key, note in candidates.items():
        kind = _candidate_kind(note)
        topic = _text(note.get('topic')).strip() or ('작업 방식' if kind == '개인 선호' else '업무 기준')
        groups.setdefault((kind, topic), []).append((key, note))
        i, j, d = note.get('case_index'), note.get('logic_input'), note.get('decision_id')
        if type(j) is int and isinstance(d, str) and d in audited.get(j, {}):
            target, label = f'review-{j}-proof-{d}', f'{d} 요청과 구현 비교'
        elif type(i) is int and 1 <= i <= len(cases):
            target, label = f'case-{i}', '업무서와 처리 과정'
        else:
            continue
        sources[key] = (target, label)
        reverse.setdefault(target, []).append((anchor('map-note', key), key))
    return groups, sources, reverse


def _map_note(data):
    notes = []
    if data.get('partial'):
        notes.append('일부 기록만 분석했습니다. 수집 범위와 누락을 확인하세요.')
    if data.get('omitted'):
        notes.append('지도에서 생략한 항목 ' + _text(data['omitted']) + '개')
    return ' '.join(notes)


def _possible(action):
    # A current skill definition can explain an invocation but cannot prove a past action.
    return action.get('basis') == 'skill' or action.get('status') == 'possible'


def _action_state(action):
    if _possible(action):
        return '스킬 설명에만 있음'
    origin = {'request': '사용자 요청', 'skill_args': '스킬에 전달한 조건',
              'observed': '실행 기록'}.get(action.get('basis'), '기록')
    status = {'requested': '요청만 확인', 'invoked': '호출 확인', 'result': '응답 확인',
              'error': '오류 확인', 'mixed': '서로 다른 결과'}.get(action.get('status'), '결과 미확인')
    if status == '요청만 확인' and origin == '사용자 요청':
        return status
    return origin + ' / ' + status


def _activities(data):
    known = {(p['id'], w['id']) for p in data.get('projects', []) for w in p['works']}
    for row in data.get('focus_activities', data.get('activities', [])):
        if _possible(row):
            continue
        links = [(p + ' / ' + w, anchor('map-work', p + '/' + w))
                 for p, w in row.get('links', []) if (p, w) in known]
        yield row, links


def _naming_note(data):
    naming = data.get('naming') or {}
    if not naming.get('reviewed'):
        return ''
    note = f"현재 AI가 작업 기록 {naming['reviewed']}건을 검토했습니다."
    if naming.get('groups'):
        merged = any(w.get('name_source') == 'model' and w.get('group_size', 1) > 1
                     for p in data.get('projects', []) for w in p['works'])
        note += ' 같은 목적의 요청과 재시도를 묶어' if merged else ''
        note += f" 업무 {naming['groups']}개에 이름을 붙였습니다."
    if naming.get('uncertain'):
        note += f" 목적이 불분명한 기록 {naming['uncertain']}건은 미분류로 남겼습니다."
    return note + ' 업무명은 실행 성공이나 결과의 정확성을 보장하지 않습니다.'


def _work_counts(work):
    counts = ['세션 ' + _text(work['sessions']) + '개']
    if work.get('request_count'):
        counts.insert(0, '요청 ' + _text(work['request_count']) + '건')
    if work.get('name_source') == 'model':
        size = work.get('group_size', 1)
        counts.insert(0, f'AI 분류 (기록 {size}건 묶음)' if size > 1 else 'AI 분류')
    return ' / '.join(counts)


def _show_sequence(work, steps):
    # A coarse sequence cannot represent separate retries or distinguish
    # adjacent lookups. The individual cases and action evidence remain intact.
    return (not work.get('name_source') and len(steps) >= 2
            and all(a != b for a, b in zip(steps, steps[1:])))


ACTION_NOTE = ('같은 요청에서 반복된 동작은 한 번만 셉니다. '
               '응답 확인은 관련 도구가 답했다는 뜻이며 결과물의 완성도나 정확성까지 보장하지 않습니다.')


def _activity_scope(data):
    skipped, short = data.get('activity_filtered', 0), data.get('activity_truncated', 0)
    return ' '.join(x for x in (
        f'보조 작업과 중복 단계 등 {skipped}종은 주요 동작에서 제외했습니다.' if skipped else '',
        f'표시 한도를 넘어 주요 동작 {short}종을 더 표시하지 못했습니다.' if short else '') if x)


def _skill_coverage(data):
    if not data.get('skills_seen'):
        return ''
    return (f"기록에 나온 스킬 {data['skills_seen']}종 중 {data.get('skills_described', 0)}종의 설명에서 "
            "동작을 파악했습니다. 설명에만 있는 동작은 횟수에서 제외했습니다.")


SOP_REVIEW = '기록에서 정리한 초안입니다. 실제 적용 전 담당자가 절차와 예외를 검토하고 승인해야 합니다.'
SOP_FIELDS = (('objective', '업무 목적'), ('trigger', '시작 조건'), ('input', '필요 자료'),
              ('check', '확인 기준'), ('handoff', '결과 전달'))


def _sop_view(work):
    """Join step labels to their original records without losing unlisted actions or hints."""
    sop = work.get('sop') or {}
    steps = [s for s in sop.get('steps', []) if s.get('action')]
    labels = {s['action'] for s in steps}
    details, remaining = {}, []
    for action in work.get('actions', []):
        if action['label'] in labels and not _possible(action):
            details.setdefault(action['label'], []).append(action)
        else:
            remaining.append(action)
    return sop, steps, details, remaining


def _sop_markdown(sop, steps, details, sources):
    lines = ['  - **SOP 초안** / 담당자 검토 전']
    for key, title in SOP_FIELDS:
        if key == 'check':
            for index, step in enumerate(steps, 1):
                action = step['action']
                lines.append('    - **' + str(index) + '. ' + md(action) + '** / '
                             + md(step.get('status') or '확인 필요'))
                for record in details.get(action, []):
                    lines.append('      - 기록 ' + md(record['count']) + '회 / '
                                 + _map_refs(record, sources, markdown=True))
        if sop.get(key):
            lines.append('    - **' + title + '** ' + md(sop[key]))
    lines += ['    - 근거 ' + _map_refs(sop, sources, markdown=True), '    - ' + SOP_REVIEW]
    return lines


def _controls(sop, charts):
    """Generic suggestions are not an additional rule, exception or delivery instruction."""
    yield '시작 조건', sop.get('trigger')
    yield '준비 자료 제안', sop.get('input')
    if not any(k.get('basis') == '검토 제안' for chart in charts for k in chart['knowledge']):
        yield '확인 제안', sop.get('check')
    if not any(chart['decisions'] for chart in charts):
        yield '인계 제안', sop.get('handoff')


def _project_sections(data, views):
    """Keep the same anchors and ordering in both documents. Put all one-offs last."""
    pairs = list(zip(data.get('projects', []), views))
    processes = [(p, v, v['processes'], False) for p, v in pairs if v['processes']]
    other = [(p, v, v['other'], True) for p, v in pairs if v['other']]
    known = {(p['id'], w['id']) for p, _, rows, _ in processes for w in rows}
    repeated = []
    for match in data.get('repeated', []):
        links = [(pid, wid) for pid, wid in match['links'] if (pid, wid) in known]
        if len({pid for pid, _ in links}) > 1:
            repeated.append((match['title'], links))
    return processes + other, sum(len(rows) for _, _, rows, _ in other), repeated


def _route_index(data):
    for project in data.get('projects', []):
        for work in project_summary(project)['processes']:
            charts = work.get('flows', [])
            if any(chart.get('decisions') for chart in charts):
                target = anchor('map-work', _text(project['id']) + '/' + _text(work['id']))
                yield target, work['id'] + '  ' + work['title']


CASE_NOTE = ('업무서의 조건과 건별 판단 순서, 종료 여부, 재처리 횟수를 대조했습니다. '
             '횟수는 실제로 그 경로를 지난 횟수입니다. 조건식과 최종 수치의 정확성은 원자료로 별도 검산해야 합니다.')


def _case_note(data):
    if data['recorded_only']:
        return '세션에 남은 업무서의 판단 기준입니다. 실제로 선택한 분기와 건별 결과는 확인하지 않았습니다.'
    return CASE_NOTE


def _case_origin(case):
    refs = ', '.join(case['requests'])
    if 'id' not in case:
        return '세션에서 읽은 업무서 / ' + refs
    version = '기록 속 업무서와 일치' if case['matched'] else '당시 업무서 버전 미확인'
    return f"{'업무 요청 ' + refs if refs else '연결된 요청 미확인'} / {version} / 업무서.md, trace.csv, result.csv"


def _matched_case(work, data):
    """A name alone cannot attach someone else's counts to a project."""
    refs = {ref for chart in work.get('flows', []) for ref in chart.get('refs', [])
            if re.fullmatch(r'S\d+:L\d+', ref)}
    matches = [(i, case) for i, case in enumerate(data.get('cases', []), 1)
               if case.get('matched') and case.get('title') == work.get('title')
               and refs.intersection(case.get('requests', []))]
    return matches[0] if len(matches) == 1 else None


def _brief_work(work, case):
    """Skip redundant diagrams, never independent branches, failures or rules."""
    charts = work.get('flows', [])
    if any(c.get('decisions') or c.get('omitted') for c in charts):
        return False
    if any(note.get('basis') != '검토 제안' and note.get('candidate') not in work.get('candidates', [])
           for c in charts for note in c.get('knowledge', [])):
        return False
    if not case:
        return (len(charts) == 1 and len(charts[0].get('steps', [])) == 1
                and all(action.get('status') == 'requested' for action in work.get('actions', [])))
    requests = set(case[1].get('requests', []))
    return (not any(a.get('status') in ('error', 'mixed') for a in work.get('actions', []))
            and all(chart.get('refs') and set(chart['refs']) <= requests for chart in charts))


def _case_html(data, note_links=None):
    if 'cases' not in data:
        return ''
    from work_decision_view import case_evidence, case_excerpts
    cases = data['cases']
    out = ['<section id="case-index"><h3>업무별 분기와 처리 결과</h3>']
    for issue in data['case_errors']:
        out.append('<p class="map-warning">' + esc(issue) + '</p>')
    if cases:
        out.append('<p class="section-lead">' + _case_note(data) + '</p><nav class="case-links" aria-label="판단 이력 대조">')
        for i, case in enumerate(cases, 1):
            out.append(f'<a href="#case-{i}"><strong>{esc(case["title"])}</strong>{esc(case["summary"])}</a>')
        out.append('</nav>')
    for i, case in enumerate(cases, 1):
        out.extend([f'<article class="case-report" id="case-{i}"><h3>{esc(case["title"])}</h3>',
                    '<p class="section-lead">' + esc(_case_origin(case)) + '</p>',
                    '<div class="map-meta"><b>' + esc(case["summary"]) + '</b>'])
        for name, count in case['counts'].items():
            out.append(f'<span>{esc(name)} <b>{count:,}건</b></span>')
        logic = data.get('logic', [])
        out.append('</div>')
        if related := (note_links or {}).get(f'case-{i}'):
            out.append('<div class="map-tags">관련 지식 ' + ''.join(
                f'<a class="map-ref knowledge" href="#{target}">{esc(key)}</a>' for target, key in related) + '</div>')
        if case.get('similar_input'):
            out.append('<p class="section-lead">코드 구조가 비슷한 별도 폴더의 자료로 이동할 수 있습니다. 아래 처리 횟수는 이 업무 폴더의 기록에만 해당합니다.</p>')
        out.extend([flow_html(case['flow'], f'case-{i}', evidence=case_evidence(case, logic, f'case-{i}'),
                              excerpts=case_excerpts(case, logic)),
                    '<a class="quick-link" href="#case-index">전체 업무로 돌아가기 ↑</a></article>'])
    return ''.join(out) + '</section>'


def _logic_report(reports, *, web, note_links=None):
    from work_decision_view import diagram_markdown, report_html
    from work_rule_audit import STATES, NOTE, decision_summary

    if web:
        return [report_html(reports, note_links=note_links)]
    out = ['## 요청 조건과 구현 대조', '', decision_summary(reports), '', NOTE, '']
    for report in reports:
        checks = report['checks']
        mismatched = sum(c['state']=='different' for c in checks)
        unknown = sum(c['state']=='unknown' for c in checks)
        out += [f"### 입력{report['input']} {md(report['title'])}", '',
                f'불일치 {mismatched}개 / 확인 필요 {unknown}개 / 일치 {len(checks)-mismatched-unknown}개', '']
        for note in report.get('provenance', []):
            out.extend([md(note), ''])
        info = report['structure']
        if info:
            if info.get('definitions_only'):
                out += ['함수 정의에서 조건을 확인했습니다. 실제 호출 여부는 확인되지 않았습니다.', '']
            out += [md(f"Python 구조  분기 {info['branches']}개, 반복 {info['loops']}개, 함수 {info['functions']}개 / "
                       + ', '.join(info['operations'])), '']
        out.extend(diagram_markdown(report))
        out += ['요청 조건은 사용자 요청을 모델이 해석한 식입니다.', '']
        for key in dict.fromkeys(c['id'] for c in checks):
            items = [c for c in checks if c['id'] == key]
            if re.fullmatch(r'D[1-9]\d?', key):
                out += [f'<a id="review-{int(report["input"])}-proof-{key}"></a>', '']
            if items[0].get('quote'):
                item = items[0]
                out += [md(f"{key}  {item['origin']}  “{item['quote']}”"), '']
            for c in sorted(items, key=lambda item:item['state']=='match'):
                ok = c['state']=='match'
                loc = f" / 업무서 {c['line']}행" if c.get('line') else ''
                place = c['place'] + (f" ({c['count']:,}셀)" if c['count']>1 else '')
                out.extend(['#### ' + md(f"{STATES[c['state']]}   {key}   {place}{loc}"), ''])
                if c.get('source_text'):
                    out.extend([md(c['source_location'] + ' 원문'), '', '    ' + c['source_text'].replace('\n','\n    '), ''])
                for field in ('delta','reason'):
                    if c.get(field):
                        out.extend([md(c[field]), ''])
                if c.get('measured'):
                    prefix = '요청의 선행 조건을 만족한 ' if c.get('gate') else ''
                    out.extend([prefix + f"엑셀 입력 {c['measured']:,}행 중 {c['impact']:,}행에서 이 조건의 판정이 달라집니다.", ''])
                    if c.get('raw_measured',0)>c['measured']:
                        out.extend([f"선행 조건을 적용하지 않으면 {c['raw_measured']:,}행 중 {c['raw_impact']:,}행입니다.", ''])
                if 'expect' in c:
                    if c.get('gate'):
                        out.extend([md('영향 집계 대상    ' + c['gate']), ''])
                    out.extend([md(('공통 조건    ' if ok else '요청 조건    ') + c['expect']), ''])
                    if not ok and 'actual' in c:
                        out.extend([md('구현 조건    ' + c['actual']), ''])
    return out


def _account_markdown(data, sessions, *, logic_only=False):
    sources, candidates, backlinks = _map_index(data, sessions)
    lines = []
    if data.get('logic'):
        lines.extend(_logic_report(data['logic'], web=False))
    if _map_note(data):
        lines += [md(_map_note(data)), '']
    if _skill_coverage(data):
        lines += [md(_skill_coverage(data)), '']
    if 'cases' in data:
        lines += ['## 업무별 분기와 처리 결과', '']
        lines += [md(issue) for issue in data['case_errors']]
        if data['cases']:
            lines += [_case_note(data), '']
        for i, case in enumerate(data['cases'], 1):
            lines += [f'<a id="case-{i}"></a>', '']
            lines += ['### ' + md(case['title']), '', md(_case_origin(case)), '', md(case['summary']), '']
            lines.extend(flow_markdown(case['flow']))
            for ref, quote in case.get('user_quotes', []):
                lines.extend([md(f'업무 요청 {ref} “{quote}”'), ''])
            for key, site in case.get('source_sites', {}).items():
                lines.extend([md(f"{key} / 현재 코드 {site['source_location']}"), '', '    ' + site['source_text'].replace('\n','\n    '), ''])
            if case.get('similar_input'):
                lines.extend([f"비교 자료는 입력{case['similar_input']}입니다. 코드 구조가 비슷한 별도 폴더이며 처리 건수는 합산하지 않습니다.", ''])
    if logic_only:
        return lines
    routes = list(_route_index(data))
    if routes:
        lines += ['## 판단과 분기가 있는 업무', '']
        lines += ['- [' + md(name) + '](#' + target + ')' for target, name in routes]
        lines += ['', 'S1은 작업, D1은 판단입니다. 근거 S01:L4는 첫 번째 세션의 4번째 줄입니다.', '']
    activities = list(_activities(data))
    if activities or _activity_scope(data):
        lines += ['## 어떤 일을 맡겼나요?', '', ACTION_NOTE, '', _activity_scope(data), '']
    if activities:
        lines += [
                  '| 구체적인 동작 | 기록 횟수 | 세션 | 프로젝트 | 확인된 범위 | 관련 업무 |',
                  '| --- | ---: | ---: | ---: | --- | --- |']
        for action, links in activities:
            cells = [md(action[k]) for k in ('label', 'count', 'sessions', 'projects')]
            cells += [md(_action_state(action)), ', '.join('[' + md(t) + '](#' + a + ')' for t, a in links)]
            lines.append('| ' + ' | '.join(cells) + ' |')
        lines.append('')
    lines += ['## 프로젝트별 업무 지도', '', '기억과 지식은 검토용 후보입니다. 개인 저장소에 자동으로 저장하지 않습니다.', '']
    if note := _naming_note(data):
        lines += [md(note), '']
    sections, other_count, repeated = _project_sections(data, [project_summary(p) for p in data.get('projects', [])])
    for title, links in repeated:
        lines.append('- 여러 프로젝트에서 같은 이름으로 요청한 업무 ' + md(title) + ' / ' +
                     ', '.join('[' + md(p) + '](#' + anchor('map-work', p + '/' + w) + ')' for p, w in links))
    other_started = False
    for project, view, works, simple in sections:
        if simple:
            if not other_started:
                lines += [f'<details><summary>단순 요청과 미분류 작업 ({other_count}건)</summary>', '',
                          '한 번의 조회나 짧은 확인처럼 독립적인 절차를 확인하기 어려운 업무입니다.', '']
                other_started = True
            lines += ['#### ' + md(view['label']) + f' / {len(works)}건', '']
        else:
            lines += ['### ' + ' '.join(filter(None, (md(view['label']), md(view['description'])))), '',
                      f"프로세스 {len(works)}개 / 프로젝트 전체 세션 {md(project['sessions'])}개", '']
        for work in works:
            target = anchor('map-work', _text(project['id']) + '/' + _text(work['id']))
            purpose = (md(work['purpose']) + ' / ') if work.get('purpose') else ''
            lines += ['- <a id="' + target + '"></a>**' + md(work['title']) + '** / ' + purpose + md(_work_counts(work))]
            if case := _matched_case(work, data):
                lines.append(f"  - [업무서와 처리 이력](#case-{case[0]}) / {md(case[1]['summary'])}")
            sop, steps, details, remaining = _sop_view(work)
            charts = work.get('flows', [])
            brief = _brief_work(work, case)
            if brief:
                lines += ['', '<details><summary>전체 회차의 동작과 근거</summary>', '']
                remaining = work.get('actions', [])
            elif sop and charts:
                lines += ['  - **SOP 초안** / 담당자 검토 전']
                for label, value in _controls(sop, charts):
                    if value:
                        lines.append(f'  - **{label}** {md(value)}')
                lines += ['']
                for index, chart in enumerate(charts, 1):
                    if len(charts) > 1:
                        lines += ['**사례 ' + str(index) + '**', '']
                    if chart.get('refs'):
                        lines += ['사례 근거 ' + _map_refs({'evidence':chart['refs']}, sources, markdown=True), '']
                    lines.extend(flow_markdown(chart))
                lines += ['<details><summary>전체 회차의 동작과 근거</summary>', '']
                remaining = work.get('actions', [])
            elif sop:
                lines.extend(_sop_markdown(sop, steps, details, sources))
            for action in remaining:
                if _possible(action):
                    continue
                lines.append('  - ' + md(action['label']) + ' / 기록 ' + md(action['count']) + '회 / '
                             + md(_action_state(action)) + ' / ' + _map_refs(action, sources, markdown=True))
            hints = [md(a['label']) for a in work.get('actions', []) if _possible(a)]
            if hints:
                lines.append('  - 스킬 설명에 나온 동작 (수행 미확인) — ' + ', '.join(hints))
            links = ['[' + md(key) + '](#' + anchor('map-note', key) + ')'
                     for key in work.get('candidates', []) if key in candidates]
            if links:
                lines.append('  - 관련 후보 ' + ', '.join(links))
            if brief or (charts and sop):
                lines += ['', '</details>']
            lines += ['', '  <details><summary>근거와 사용 도구</summary>', '',
                      '  근거 ' + _map_refs(work, sources, markdown=True)]
            if work.get('tools'):
                lines += ['', '  관찰 도구 ' + ', '.join(md(t) for t in work['tools'])]
            if not case and _show_sequence(work, work.get('sequence', [])):
                lines += ['', '  대표 요청 순서 ' + ' → '.join(md(step) for step in work['sequence'])]
            lines += ['', '  </details>', '']
            if not sop and not brief:
                for chart in charts:
                    lines.extend(flow_markdown(chart))
    if other_count:
        lines += ['', '</details>', '']
    if candidates:
        lines += ['### 개인 기억과 업무 지식 후보', '',
                  '저장하려면 이 보고서를 지정하고 “/work-context-catalog 이 보고서의 '
                  + md(next(iter(candidates))) + '을 이 프로젝트에 저장해 줘”처럼 요청하세요.', '']
        groups, destinations, _ = _note_index(data, candidates)
        last_kind = None
        for (kind, topic), notes in sorted(groups.items(), key=lambda pair: pair[0][0]):
            if last_kind != kind:
                lines += ['### ' + kind, '', *NOTE_GUIDE[kind], '']
                last_kind = kind
            lines += ['#### ' + md(topic), '']
            for key, candidate in notes:
                category = ' / ' + md(candidate['category']) if candidate.get('category') else ''
                lines.append('- <a id="' + anchor('map-note', key) + '"></a>**' + kind + ' '
                             + md(key) + category + '** ' + md(candidate['text']))
                if kind == '개인 선호':
                    lines.append(_preference_origin(key, candidate, backlinks[key], markdown=True))
                if candidate.get('detail_context'):
                    lines.append('  - ' + md(candidate['detail_context']))
                observed = '  - 관찰 ' + md(candidate['count']) + '회'
                if candidate.get('evidence') or not candidate.get('detail_context'):
                    observed += ' / 근거 ' + _map_refs(candidate, sources, markdown=True)
                lines.append(observed)
                if key in destinations:
                    dest, label = destinations[key]
                    lines.append(f'  - [{label}](#{dest})')
                if kind != '개인 선호' and backlinks[key]:
                    lines.append('  - 관련 업무 ' + ', '.join(
                        '[' + md(pid) + ' / ' + md(work['title']) + '](#'
                        + anchor('map-work', _text(pid) + '/' + _text(work['id'])) + ')' for pid, work in backlinks[key]))
            lines.append('')
    else:
        lines += ['확인할 개인 기억이나 업무 지식 후보가 없습니다.', '']
    return lines


def _map_scope(coverage):
    if coverage.get('session_scope') == 'project':
        return '지정한 프로젝트만'
    if coverage.get('session_scope') == 'account' and coverage.get('auto_provider') == 'claude':
        return '현재 Claude Code 프로필의 모든 프로젝트'
    return ''


def render_markdown(report):
    """Same editable, source-linked asset document is saved and embedded in HTML."""
    analysis = report.get('work_analysis', {})
    assets, sessions = report.get('assets', []), report.get('sessions', [])
    definitions_index = definition_index(assets)
    knowledge = report.get('knowledge_analysis')
    lines = ['# 업무·도메인 자산 검토본', '',
             '- 문서 형식: work-context-assets / 1',
             '- 생성 시각: ' + md(report.get('generated_at') or '미기록'),
             '- 자료 상태: 기록 기반 후보 · 담당자 검토 전']
    if 'account_map' in report and not report.get('logic_only') and (scope := _map_scope(report.get('coverage', {}))):
        lines.append('- 기록 수집 대상 / ' + scope)
    if not report.get('documents_only'):
        lines.append('- 자동 합산 원본: catalog.json')
    lines.append('')
    if 'account_map' in report:
        lines[0] = '# 내 업무 지도'
        if report.get('logic_only'):
            return '\n'.join(['# 업무 기준 검토', '', lines[3], ''] +
                             _account_markdown(report['account_map'], sessions, logic_only=True)).rstrip() + '\n'
        lines.extend(_account_markdown(report['account_map'], sessions))
    elif knowledge is not None:
        lines += ['업무 지식 후보는 실제 업무에서 확인한 근거로 정리했습니다. 아래의 저장 기록 모음에서는 Skill, 기억, 지식을 남긴 업무를 따로 확인할 수 있습니다.', '']
    else:
        lines += ['전체 세션은 업무 유형으로 분류하고, 스킬이나 메모를 저장한 도구의 응답이 확인된 업무에 저장 근거를 표시했습니다. '
                  '요청과 실행, 도구 응답과 업무 성공을 구분합니다. 개인별 성과나 업무량을 평가하는 문서가 아닙니다.', '']
    lines += [
             '이 Markdown은 사람이 검토·편집하고 여러 업무의 설명을 모으는 자료입니다. '
             + ('' if report.get('documents_only') else '중복을 구분한 자동 재집계에는 함께 생성한 catalog.json을 사용합니다. ') +
             '내용을 공유하기 전 업무 이름·파일 이름·정의 설명을 확인하세요.', '']
    if knowledge is not None:
        lines.extend(_knowledge_markdown(knowledge, sessions))
    topic_rows, selected = _topic_summary(report)
    lines += ['## 전체 세션의 큰 업무 유형', '',
              '저장 여부와 관계없이 모든 세션을 분류합니다. 한 세션이 여러 유형에 포함될 수 있으며, 분류 수는 업무량이 아닙니다.', '',
              '| 업무 유형 후보 | 전체 세션 | 저장 기록 연결 | 유형만 분류 |',
              '| --- | --- | --- | --- |']
    for topic, counts in topic_rows:
        lines.append('| ' + md(topic) + ' | ' + str(counts['total']) + ' | ' + str(counts['selected'])
                     + ' | ' + str(counts['total'] - counts['selected']) + ' |')
    lines += ['', '## 세션별 분류 근거', '', '| 세션 ID | 업무 유형 후보 | 정리 범위 | 출처 |',
              '| --- | --- | --- | --- |']
    for session in sessions:
        session_id = session.get('id')
        target = '<a id="' + anchor('session', session_id) + '"></a>' if knowledge is not None or 'account_map' in report else ''
        lines.append('| ' + target + md(session_id) + ' | ' + md(', '.join(normalized_topics(session.get('topics'))))
                     + ' | ' + ('저장 기록 연결' if session.get('id') in selected else '유형만 분류')
                     + ' | ' + md(' / '.join(_origins(session))) + ' |')
    lines.append('')
    workflows = analysis.get('workflows', [])
    lines += ['## 저장 기록이 있는 업무', '', *SAVE_GUIDE, '']
    if not workflows:
        lines += ['업무와 연결된 자산 저장 응답을 찾지 못해 상세 흐름으로 묶을 근거가 부족합니다. 저장된 자산이 없다는 뜻은 아닙니다. 발견한 정의와 수집 범위를 확인하세요.', '']
    for flow in workflows:
        lines += _workflow_markdown(flow, assets, sessions, definitions_index, _agent_label(report))
    lines += ['## 보류·제외 후보', '']
    ordinary = [f for f in analysis.get('deferred_work', []) if f.get('selection_reason') == 'no_save_evidence']
    if ordinary:
        message = ('개는 저장 기록 모음의 선정 기준에 해당하지 않습니다. 추가 근거를 찾은 업무는 앞의 업무 지식 후보에 표시합니다.'
                   if knowledge is not None else '개: 상세 호출은 생략하고 전체 세션 분류에 포함했습니다.')
        lines.append('- 자산 저장 근거 없는 업무 묶음 ' + str(len(ordinary)) + message)
    for flow in analysis.get('deferred_work', []):
        if flow.get('selection_reason') != 'no_save_evidence':
            lines.append('- 보류: ' + md(flow.get('title')) + ' · ' + md(_deferred_reason(flow)) + ' / 업무 ID ' + md(flow.get('id')))
    for reason, count in analysis.get('excluded_candidates', {}).items():
        lines.append('- 제외 후보: ' + md(EXCLUDED.get(reason, reason)) + ' · ' + str(count))
    if not analysis.get('deferred_work') and not analysis.get('excluded_candidates'):
        lines.append('별도 보류·제외 후보 없음')
    lines += ['', '## 발견한 스킬·기억·지식의 정의', '',
              '정의 파일의 존재와 내용 요약입니다. 실제 사용·실행 성공을 뜻하지 않습니다.', '']
    definitions = [a for a in assets if a.get('kind') != 'configuration']
    for asset in definitions:
        lines += _definition_markdown(asset)
    if not definitions:
        lines.append('지정 범위에서 정의를 찾지 못했습니다.')
    lines += ['', '## 수집 범위와 누락', '']
    for root in report.get('roots', []):
        lines.append('- ' + md(root.get('id')) + ': ' + md(root.get('environment')) + ' (' + md(root.get('scope')) + ')')
    coverage = report.get('coverage', {})
    scan = coverage.get('session_scan', {})
    lines.append('- 세션 파일: 발견 ' + str(scan.get('files_found', 0)) + ', 읽기 ' + str(scan.get('files_scanned', 0))
                 + ', 포함 ' + str(scan.get('files_kept', 0)) + ', 부분 읽기 ' + str(scan.get('partial_files', 0)))
    for kind in ('session_filter_reasons', 'session_skip_reasons', 'warnings'):
        for reason, count in coverage.get(kind, {}).items():
            lines.append('- ' + md(reason) + ': ' + str(count))
    if coverage.get('limits'):
        lines += ['', '수집 상한 (파일·이벤트는 개수, bytes는 바이트):']
        lines += ['- ' + md(key) + ': ' + str(value) for key, value in coverage['limits'].items()]
    lines += ['', '알려진 현재 사용자 저장소와 지정한 범위만 확인했습니다. 원본 기록의 누락·수집 한도·지원하지 않는 형식이 있을 수 있습니다. '
              '일부 또는 이전 내보내기에 실행 상세가 없으면 미확인으로 남깁니다. '
              '원본은 수정하지 않았으며 다른 사람의 프로필이나 중앙 서버에 자동 접근·업로드하지 않습니다.', '']
    return '\n'.join(lines)


def _table(label, headers, rows, classes=''):
    return ('<div class="table ' + classes + '" role="region" tabindex="0" aria-label="' + esc(label) + '">'
            '<table><thead><tr>' + ''.join('<th scope="col">' + esc(h) + '</th>' for h in headers)
            + '</tr></thead><tbody>' + rows + '</tbody></table></div>')


def _knowledge_field_html(work, field, label, sources):
    rows = []
    for fact, refs in _knowledge_facts(work, field, sources):
        rows.append('<li><p>' + esc(fact['text']) + '</p>' + _html_citations(fact, refs) + '</li>')
    kind = 'ol' if field == 'procedure' else 'ul'
    body = f'<{kind}>' + ''.join(rows) + f'</{kind}>' if rows else (
        '<p class="knowledge-missing"><strong>미확인</strong> ' + KNOWLEDGE_EMPTY + '</p>')
    return '<div class="knowledge-field"><h4>' + label + '</h4>' + body + '</div>'


def _html_citations(record, refs):
    status = record.get('status')
    badge_class = status if status in KNOWLEDGE_STATUSES else 'proposed'
    links = ''.join(f'<a class="knowledge-ref" href="#{target}">{ref}</a>' for ref, target in refs)
    return ('<div class="knowledge-citations"><span class="knowledge-badge ' + badge_class + '">'
            + KNOWLEDGE_STATUSES.get(status, '검토 필요') + '</span>' + links + '</div>')


def _flow_branch_html(branch, steps):
    record, refs, paths = branch
    items = []
    for path, path_refs in paths:
        destination = _flow_destination(path, steps)
        next_step = (f'<a class="work-flow-destination" href="#{destination[3]}">단계 {destination[2]}로 이동 →</a>'
                     if destination else '')
        items.append('<li class="work-flow-path"><strong>' + esc(path.get('label') or '경로') + '</strong><p>'
                     + esc(path['action']) + '</p>' + next_step + _html_citations(path, path_refs) + '</li>')
    note = ''
    if not items:
        note = '<p class="knowledge-missing">분기 이후의 처리는 미확인입니다.</p>'
    elif len(items) == 1 and record.get('status') == 'documented':
        note = '<p class="knowledge-missing">다른 경우의 처리는 미확인입니다.</p>'
    return ('<div class="work-flow-branch"><div class="work-flow-decision">'
            '<div><span aria-hidden="true">◆</span> 분기 조건</div><p>'
            + esc(record['condition']) + '</p>' + _html_citations(record, refs) + '</div>'
            + ('<ul class="work-flow-paths">' + ''.join(items) + '</ul>' if items else '') + note + '</div>')


def _flow_html_for_knowledge(flow, sources, number, domain=None):
    lanes, steps, branches = _flow_view(flow, sources, number)
    count = sum(len(group) for group in branches.values())
    label = f'{len(steps)}단계 / 분기 {count}개' if steps or count else '근거 미확인'
    body = []
    charts = project_flows(steps, branches, domain or {}, sources)
    for chart in charts:
        body += ['<h4>' + FLOW_LANES[chart['lane']] + '</h4>',
                 flow_html(chart, f"project-{number}-{chart['lane']}")]
    if charts:
        body.append('<details><summary>원문과 근거 대조</summary>')
    for status, records in lanes.items():
        if not records:
            continue
        rows = []
        has_branches = any(branches[step[0]['id']] for step in records)
        for local, (record, refs, index, target) in enumerate(records, 1):
            linked = branches[record['id']]
            attached = ('<div class="work-flow-attached">' + ''.join(_flow_branch_html(branch, steps) for branch in linked)
                        + '</div>') if linked else ''
            rows.append(f'<li class="work-flow-entry"><div class="work-flow-step" id="{target}">'
                        f'<span class="work-flow-index">S{local} / 원문 단계 {index}</span><p>'
                        + esc(record['text']) + '</p>' + _html_citations(record, refs) + '</div>' + attached + '</li>')
        body.append('<div class="work-flow-lane ' + status + '"><h4>' + FLOW_LANES[status] + '</h4><ol class="'
                    + ('work-flow-steps with-branches' if has_branches else 'work-flow-steps') + '">'
                    + ''.join(rows) + '</ol></div>')
    if charts:
        body.append('</details>')
    if branches['']:
        body.append('<div class="work-flow-detached"><h4>흐름상 위치를 확인하지 못한 분기</h4>'
                    + '<div class="work-flow-detached-grid">' + ''.join(_flow_branch_html(branch, steps) for branch in branches[''])
                    + '</div></div>')
    if flow.get('partial'):
        body.append('<p class="knowledge-missing">일부 단계나 분기만 확인했습니다.</p>')
    if not steps and not count:
        body.append('<p class="knowledge-missing">업무 단계나 분기를 뒷받침할 근거가 없습니다.</p>')
    disclosure = ' open' if number == 1 and (steps or count) else ''
    return ('<details class="work-flow-board"' + disclosure
            + '><summary>업무 흐름도 <span class="summary-count">' + label + '</span></summary>'
            + '<div class="work-flow-body">' + ''.join(body) + '</div></details>')


def _domain_html_for_knowledge(domain, sources):
    terms = []
    for record, refs in _cited_records(domain.get('terms'), 'term', sources):
        meaning = esc(record.get('meaning') or '정의 미확인')
        conflict = '<small>정의가 서로 달라 적용 범위 확인 필요</small>' if record.get('conflict') else ''
        terms.append('<div><dt>' + esc(record['term']) + '</dt><dd><p>' + meaning + '</p>'
                     + conflict + _html_citations(record, refs) + '</dd></div>')
    rules = []
    for record, refs in _cited_records(domain.get('rules'), 'text', sources):
        kind = DOMAIN_RULE_KINDS.get(record.get('kind'), '업무 지식')
        rules.append('<li><strong>' + kind + '</strong><p>' + esc(record['text']) + '</p>'
                     + _html_citations(record, refs) + '</li>')
    term_rows = '<dl class="work-domain-terms">' + ''.join(terms) + '</dl>' if terms else (
        '<p class="knowledge-missing">확인된 업무 용어가 없습니다.</p>')
    rule_rows = '<ul class="work-domain-rules">' + ''.join(rules) + '</ul>' if rules else (
        '<p class="knowledge-missing">확인된 업무 지식이 없습니다.</p>')
    return ('<div class="work-domain-grid"><section class="work-domain"><h4>업무 용어</h4>' + term_rows
            + '</section><section class="work-domain"><h4>재사용할 업무 지식</h4>' + rule_rows + '</section></div>')


def _knowledge_work_html(work, number, session_index):
    sources = _knowledge_sources(work, number)
    fields = ''.join(_knowledge_field_html(work, field, label, sources) for field, label in KNOWLEDGE_FIELDS)
    flow = work.get('flow')
    domain = work.get('domain_knowledge')
    diagram = _flow_html_for_knowledge(flow, sources, number, domain) if isinstance(flow, dict) else ''
    terminology = _domain_html_for_knowledge(domain, sources) if isinstance(domain, dict) else ''
    gaps = ''.join('<li>' + esc(gap) + '</li>' for gap in work.get('gaps', []))
    if gaps:
        gaps = ('<div class="knowledge-gaps"><h4>추가 확인이 필요한 내용</h4><ul>' + gaps + '</ul></div>')
    source_rows = []
    for ref, target, source in sources.values():
        kind, details = _knowledge_source_details(source)
        session_id = _knowledge_session_id(source, session_index)
        display = ' / '.join(esc(value) for value in details)
        if session_id:
            display += ' / ' + _source_link(session_id, '세션 파일 위치')
        source_rows.append(f'<li id="{target}"><strong>{ref}</strong><span>{kind}</span>'
                           + ('<small>' + display + '</small>' if display else '') + '</li>')
    source_panel = ''
    if source_rows:
        source_panel = ('<details class="knowledge-sources"><summary>근거와 기록 위치 <span class="summary-count">'
                        + str(len(source_rows)) + '개</span></summary><ul>' + ''.join(source_rows) + '</ul></details>')
    return ('<article class="knowledge-work"><h3>' + esc(work.get('title') or '업무 이름 미확인') + '</h3>'
            + diagram + '<div class="knowledge-grid">' + fields + '</div>' + terminology
            + gaps + source_panel + '</article>')


def _knowledge_html(analysis, sessions):
    counts = ''.join('<li>' + esc(count) + '</li>' for count in _knowledge_counts(analysis))
    session_index = _session_prefix_index(sessions)
    works = ''.join(_knowledge_work_html(work, number, session_index)
                    for number, work in enumerate(analysis.get('workflows', []), 1))
    return ('<section class="report-section card" id="knowledge"><h2>업무 지식 후보</h2>'
            '<p class="section-lead">' + KNOWLEDGE_LEAD + '</p>'
            + ('<ul class="knowledge-counts" aria-label="업무 지식 확인 범위">' + counts + '</ul>' if counts else '')
            + (works or '<p class="empty-state">연결한 업무 지식 후보가 없습니다. 수집 범위와 누락을 확인하세요.</p>')
            + '</section>')


def _source_link(session_id, label=None):
    return '<a href="#' + anchor('session', session_id) + '">' + esc(label or _text(session_id)[:12]) + '</a>'


def _event_rows(events, session_id):
    rows = []
    for event in events:
        status = event.get('status') if event.get('status') in STATUS else 'unconfirmed'
        purpose, basis = _purpose(event)
        rows.append('<tr><td><span class="ordinal">' + esc(event.get('ordinal', '')) + '</span></td><td><strong>'
            + esc(purpose) + '</strong><small class="purpose-basis">' + esc(basis)
            + '</small><code>' + esc(event.get('operation') or '도구 호출') + ' · ' + esc(event.get('tool'))
            + '</code></td><td>' + esc(event.get('target') or '대상 정보 미수집')
            + '</td><td><span class="status ' + status + '">' + _status(event) + '</span></td><td>'
            + _source_link(session_id) + '<small>호출 ' + esc(_text(event.get('id'))[:12]) + '</small><small>'
            + esc(_event_note(event)) + '</small></td></tr>')
    return ''.join(rows)


def _execution_html(flow, actor='Claude Code·Codex'):
    episodes = flow.get('episodes', [])
    count = len(_known_events(flow))
    chunks = ['<details class="execution-detail"><summary>' + esc(actor) + '가 실제 한 동작 보기'
              + '<span class="summary-count">' + str(count) + '개 호출 근거</span></summary>'
              '<p class="muted">요청 뒤에 기록된 실제 호출을 순서대로 확인합니다. '
              '하려던 일은 호출 설명 또는 코드·인자에서 확인한 범위로 풀어 썼습니다. '
              '‘응답 관찰’은 응답이 돌아왔다는 뜻이며 업무 성공을 뜻하지 않습니다. '
              '원문 명령·쿼리·결과와 하위 작업자의 내부 기록은 포함하지 않습니다.</p>']
    for index, episode in enumerate(episodes, 1):
        events = _events(episode)
        chunks.append('<details class="episode"' + (' open' if len(episodes) == 1 else '')
            + '><summary>관찰 묶음 ' + str(index) + ' · ' + str(len(events)) + '개 호출'
            + '</summary><p class="evidence-line">세션 ' + _source_link(episode.get('session_id'))
            + ' · 요청 근거 ' + esc(', '.join(_text(r)[:12] for r in episode.get('request_ids', []))) + '</p>')
        if events:
            chunks.append(_table('관찰 묶음 ' + str(index) + ' 실제 동작 표',
                ['순서', '하려던 일·처리 설명', '확인 가능한 대상', '결과 상태', '관찰 근거'],
                _event_rows(events, episode.get('session_id')), 'execution-table'))
        else:
            chunks.append('<p class="empty-state">이 묶음에 연결할 실행 상세 근거가 없습니다. 이전 내보내기이거나 '
                          '연결·수집 범위가 부족할 수 있습니다. 미실행으로 단정하지 않습니다.</p>')
        if episode.get('execution_partial') or episode.get('partial'):
            chunks.append('<p class="note">일부 기록만 확인했습니다. 목록 밖의 동작·결과는 미확인입니다.</p>')
        chunks.append('</details>')
    if not episodes:
        chunks.append('<p class="empty-state">연결 가능한 관찰 묶음이 없습니다.</p>')
    chunks.append('</details>')
    return ''.join(chunks)


def _domain_html(flow, assets, index=None):
    candidates = related_definitions(flow, assets, index)
    content = ''
    for asset, words in candidates:
        content += '<article class="domain-item"><h4><a href="#' + anchor('asset', asset.get('id')) + '">' + esc(asset.get('title')) + '</a></h4><p>'
        content += esc(asset.get('description') or '제목만 확인했습니다. 세부 업무 규칙은 미확인입니다.') + '</p><small>'
        content += esc(KINDS.get(asset.get('kind'), '참고 문서')) + ' · 연결 근거: ' + esc(', '.join(words)) + '</small></article>'
    return '<details class="domain-detail"><summary>재사용할 업무 지식·도메인 후보 보기</summary><p>업무 대상과 문서 제목·설명의 단어가 겹친 후보입니다. 실제 적용한 기준이나 검증된 규칙은 아닙니다.</p>' + ('<div class="domain-grid">' + content + '</div>' if content else '<p class="empty-state">직접 연결할 정의를 찾지 못했습니다. 용어·판정 기준을 새로 추정하지 않습니다.</p>') + '</details>'


def _flow_html(flow, assets, index=None, actor='Claude Code·Codex'):
    steps = _steps(flow)
    inputs, outputs = _input_output(flow)
    badges = '<span class="badge">저장 도구 응답 확인</span>'
    if flow.get('failure_mentioned'):
        badges += '<span class="badge caution">오류·실패 언급</span>'
    if flow.get('partial'):
        badges += '<span class="badge caution">일부 기록</span>'
    sequence = ''.join('<li class="workflow-step"><span class="step-number">' + str(i + 1)
        + '</span><h4>' + esc(s.get('target')) + '</h4><p>' + esc(s.get('operation'))
        + '</p><small>요청 ' + str(s.get('request_ordinal', 0) // 100) + '에서 확인</small>'
        + ('<small>' + esc(FOLLOWUP_LINKS[s['followup_link']]) + '</small>'
           if s.get('followup_link') in FOLLOWUP_LINKS else '') + '</li>' for i, s in enumerate(steps))
    variants = ''
    if flow.get('sequence_variants', 0) > 1:
        variants = '<details class="variants"><summary>관찰된 진행 방식 ' + str(flow['sequence_variants']) + '종 비교</summary><ul>'
        seen = set()
        for episode in flow.get('episodes', []):
            text = ' → '.join(_text(s.get('target')) + ' · ' + _text(s.get('operation')) for s in episode.get('steps', []))
            if text not in seen:
                variants += '<li>' + esc(text) + '<small>출처 ' + _source_link(episode.get('session_id')) + '</small></li>'
                seen.add(text)
        variants += '</ul></details>'
    tools = ', '.join(_text(k) + ' ' + str(v) + '회' for k, v in flow.get('tools', {}).items()) or '관찰된 호출 없음'
    records = _asset_evidence(flow)
    evidence = (f'<details class="flow-reasons"><summary>이 업무를 선정한 근거 {len(records)}건</summary>'
                '<p>저장 도구가 응답한 기록입니다. 세션 번호를 누르면 해당 대화의 출처를 확인할 수 있습니다.</p><ul>')
    for sid, kind, target, calls in _save_groups(records):
        evidence += (f'<li>{esc(kind)} <b>{esc(target)}</b> / 응답 {len(calls)}회 '
                     f'<small>세션 {_source_link(sid)}</small><details><summary>호출 번호</summary>'
                     + ', '.join(esc(call[:12]) for call in calls) + '</details></li>')
    evidence += '</ul><small>호출 응답을 확인한 근거입니다. 현재 파일의 존재·내용이나 저장 성공을 추가 검증한 것은 아닙니다.</small></details>'
    if not records:
        badges = badges.replace('저장 도구 응답 확인', '저장 근거 미확인')
        evidence = ''
    return '<article class="workflow-card card" id="' + anchor('work', flow.get('id')) + '"><div class="flow-heading"><div><div class="badges">' + badges + '</div><h3>' + esc(_flow_title(flow)) + '</h3><small>업무 ID ' + esc(flow.get('id')) + '</small></div><div class="frequency"><strong>' + str(flow.get('occurrences', 0)) + '</strong><span>관찰 묶음</span></div></div><p class="save-brief">' + esc(_save_summary(records)) + '</p><div class="flow-summary"><div><span>요청된 입력 자료</span><b>' + esc(' / '.join(inputs) or '읽기 대상 미확인') + '</b></div><div><span>요청된 결과물</span><b>' + esc(' / '.join(outputs) or '결과물 형태 미확인') + '</b></div><div><span>결과물 완성·정확성</span><b>실행 결과 미확인</b></div></div><h4 class="flow-label">요청한 업무 흐름</h4><p class="flow-caption">요청에서 확인한 순서입니다. 실제 호출 내역은 아래 ‘실제 한 동작 보기’에서 확인하세요.</p><ol class="workflow-steps" aria-label="' + esc(flow.get('title')) + ' 요청 진행 순서">' + sequence + '</ol>' + evidence + _execution_html(flow, actor) + variants + _domain_html(flow, assets, index) + '<details class="flow-evidence"><summary>출처와 관찰 범위</summary><p>관련 세션: ' + ', '.join(_source_link(s) for s in flow.get('session_ids', [])) + '</p><p>' + '<br>'.join('<code>' + esc(o) + '</code>' for o in _origins(flow)) + '</p><p>이 업무의 요청 구간에서 관찰한 도구 호출 (개별 단계와 직접 연결은 미확인): ' + esc(tools) + '</p><p>실제 호출 상세는 요청 이후 같은 대화의 기록을 연결한 것입니다. 개별 처리 단계에 자동 대응하거나 업무 성공으로 판단하지 않습니다.</p></details></article>'


def _activity_html(activities):
    rows = []
    for action, links in activities:
        links_html = ''.join('<a href="#' + target + '">' + esc(label) + '</a>' for label, target in links)
        rows.append('<li><div><strong>' + esc(action['label']) + '</strong><small>'
                    + esc(_action_state(action)) + '</small></div><div class="map-frequency">기록 <b>'
                    + esc(action['count']) + '회</b><small>세션 ' + esc(action['sessions'])
                    + '개 / 프로젝트 ' + esc(action['projects']) + '개</small></div>'
                    + '<div class="map-jump">' + links_html + '</div></li>')
    if not rows:
        return ''
    return ('<h3 id="map-activities">어떤 일을 맡겼나요?</h3><p class="section-lead">' + ACTION_NOTE
            + '</p><ul class="map-activities">' + ''.join(rows[:6]) + '</ul>'
            + ('<details><summary>다른 동작 ' + str(len(rows)-6) + '개 더 보기</summary>'
               '<ul class="map-activities">' + ''.join(rows[6:]) + '</ul></details>' if len(rows) > 6 else ''))


def _sop_html(sop, steps, details, sources):
    parts = ['<section class="map-sop"><header><strong>SOP 초안</strong>'
             '<span>담당자 검토 전</span></header><dl>']
    for key, title in SOP_FIELDS:
        if key == 'check' and steps:
            parts.append('</dl><ol>')
            for step in steps:
                action = step['action']
                parts.append('<li><div><strong>' + esc(action) + '</strong><span>'
                             + esc(step.get('status') or '확인 필요') + '</span></div>')
                for record in details.get(action, []):
                    parts.append('<small>기록 ' + esc(record['count']) + '회 / '
                                 + _map_refs(record, sources) + '</small>')
                parts.append('</li>')
            parts.append('</ol><dl>')
        if sop.get(key):
            parts.append('<dt>' + title + '</dt><dd>' + esc(sop[key]) + '</dd>')
    parts += ['</dl><small>근거 ', _map_refs(sop, sources), '</small><p>', SOP_REVIEW, '</p></section>']
    return ''.join(parts)


def _actions_html(work, sources, *, records_only=False):
    sop, steps, details, remaining = _sop_view(work)
    rows, hints = [], []
    for action in work.get('actions', []) if records_only else remaining:
        if _possible(action):
            hints.append(esc(action['label']))
            continue
        rows.append('<li><span>' + esc(action['label']) + '</span><small>기록 ' + esc(action['count'])
                    + '회 / ' + esc(_action_state(action)) + ' / ' + _map_refs(action, sources) + '</small></li>')
    content = _sop_html(sop, steps, details, sources) if sop and not records_only else ''
    if rows:
        content += '<ul class="map-actions">' + ''.join(rows) + '</ul>'
    if hints:
        content += ('<div class="map-hints"><b>스킬 설명에 나온 동작 (수행 미확인)</b>'
                    + ', '.join(hints) + '</div>')
    if not content:
        content = '<small>구체적인 동작을 확인할 근거가 부족합니다.</small>'
    return content


def _route_nav(data):
    links = ['<a href="#' + target + '">' + esc(name) + '</a>' for target, name in _route_index(data)]
    if not links:
        return ''
    rest = ('<details><summary>나머지 업무 ' + str(len(links) - 6) + '개</summary><div class="map-jump">'
            + ''.join(links[6:]) + '</div></details>') if len(links) > 6 else ''
    return ('<nav class="map-route-nav" aria-label="조건별 업무 찾아보기"><h3>판단과 분기가 있는 업무</h3>'
            '<div class="map-jump">' + ''.join(links[:6]) + '</div>' + rest + '</nav>')


def _map_panels(panels):
    """Native fragment links stay usable in local files with scripts blocked.

    A link to any nested piece of evidence selects its panel too. On clients
    without :has support the same links simply navigate a continuous document.
    """
    tabs, body, active = [], [], []
    for index, (target, label, content) in enumerate(panels):
        tabs.append(f'<a href="#{target}">{label}</a>')
        body.append(f'<div class="map-panel slot-{index}">{content}</div>')
        selector = ('.map-shell:not(:has(>.map-panel:not(.slot-0) :target))' if not index
                    else f'.map-shell:has(>.slot-{index} :target)')
        active.append(f'{selector}>.map-jumps a[href="#{target}"]')
    colors = ','.join(active) + '{background:#5145aa;color:white;box-shadow:0 2px 5px #34289522}'
    return ('<nav class="map-jumps" aria-label="내 업무 지도 항목">' + ''.join(tabs)
            + '</nav>' + ''.join(body)), colors


def _overview(data, views, actions, sessions, memory, knowledge, scope_label):
    process_count = sum(len(v['processes']) for v in views)
    other_count = sum(len(v['other']) for v in views)
    projects = data.get('projects', [])
    project_count = data.get('project_count', sum(p['id'] != 'P00' for p in projects))
    counts = [('map-work', '업무 프로세스', process_count), ('map-activities', '주요 동작', len(actions)),
              ('map-preferences', '개인 선호', memory), ('map-notes', '업무 지식', knowledge)]
    scope_link = f'<a href="#map-scope">{esc(scope_label)}</a> / ' if scope_label else ''
    out = ['<div class="map-overview" id="map-summary"><h3>업무 요약</h3>',
           f'<span>{scope_link}업무가 확인된 프로젝트 {esc(project_count)}개 / 검토한 세션 {len(sessions)}개</span></div>']
    if _map_note(data):
        out.append('<p class="map-warning">' + esc(_map_note(data)) + ' <a href="#coverage">범위 확인</a></p>')
    if projects or memory or knowledge:
        out.append('<div class="map-metrics">')
        for target, label, count in counts:
            enabled = (target == 'map-work' and projects) or (target == 'map-preferences') or count
            field = f'{label}<b>{count:,}</b>'
            out.append(f'<a href="#{target}">{field}</a>' if enabled else f'<div>{field}</div>')
        out.append('</div>')
    if data.get('logic'):
        from work_rule_audit import decision_summary
        states = [c['state'] for report in data['logic'] for c in report['checks']]
        flags = ''.join(f'<em class="status-{state}">{title} {states.count(state)}건</em>'
                        for state, title in [('different','불일치'), ('unknown','확인 필요')] if state in states)
        out.append('<a class="map-review" href="#decision-index"><strong>요청과 구현 대조</strong><span>'
                   + esc(decision_summary(data['logic'])) + flags + '</span><b>근거 보기 →</b></a>')
    if data.get('cases') or data.get('case_errors'):
        cases = data.get('cases', [])
        scope = f'업무 {len(cases)}개'
        if cases and all('rows' in c for c in cases):
            scope += (f" / 결과 {sum(c['rows'] for c in cases):,}건 / 판단 {sum(c['decisions'] for c in cases):,}회"
                      f" / 재처리 {sum(c['retries'] for c in cases):,}회")
        elif cases:
            scope += ' / 업무서 기준만 확인'
        if data.get('case_errors'):
            scope += f" / 확인 필요 {len(data['case_errors'])}건"
        out.append('<a class="map-review" href="#case-index"><strong>분기별 처리 이력</strong><span>'
                   + scope + '</span><b>이력 보기 →</b></a>')
    if process_count:
        out.append('<h3>주요 프로세스</h3><div class="process-list">')
        displayed = 0
        for project, view in zip(projects, views):
            for work in view['processes']:
                target = anchor('map-work', _text(project['id']) + '/' + _text(work['id']))
                case = _matched_case(work, data)
                caption = case[1]['summary'] if case else _work_counts(work)
                out.append(f'<a href="#{target}"><span>{esc(project["id"])}</span>'
                           f'<strong>{esc(work["title"])}</strong><small>{esc(caption)}</small><b>절차 보기 →</b></a>')
                displayed += 1
                if displayed == 5:
                    break
            if displayed == 5:
                break
        out.append('</div>')
    if projects:
        hint = f'<a href="#simple-list">단순 요청과 미분류 작업 {other_count}건 보기 →</a>　' if other_count else ''
        out.append(f'<p class="overview-hint">{hint}'
                   '<a href="#map-work">프로젝트 전체 보기 →</a></p>')
    elif not memory and not knowledge and not data.get('logic') and 'cases' not in data:
        out.append('<p>연결할 업무나 기억, 지식 후보가 없습니다. <a href="#coverage">수집 범위 확인</a></p>')
    return ''.join(out)


def _process_line(work, case):
    """Preview one procedure at a time, without treating branches as sequential steps."""
    charts = work.get('flows', [])
    if work.get('name_source') == 'model' and work.get('group_size', 1) > 1:
        return '', '<small>기록 ' + esc(work['group_size']) + '건 묶음</small>'
    if case or charts:
        chart = case[1]['flow'] if case else charts[0]
        steps = [step.get('label', '') for step in chart['steps']]
        decision_count = len(chart.get('decisions', []))
    else:
        steps = [step.get('action', '') for step in work.get('sop', {}).get('steps', [])]
        decision_count = 0
    if not steps:
        return '', ''
    caption = f'작업 {len(steps)}단계'
    if decision_count:
        caption += f' / 판단 {decision_count}개'
    if case:
        caption = '업무서 ' + caption
    elif len(charts) > 1:
        caption = '첫 사례 / ' + caption
    tokens = [re.search(r'(조회|수집|정제|전처리|대조|검증|분석|판정|결합|계산|집계|작성|저장|추출|확인|분류|검토|발송)(?:해|하|합|후|$)', s)
              for s in steps]
    preview = ''
    if 2 <= len(tokens) <= 6 and all(tokens):
        labels = [m[1] for m in tokens]
        if _show_sequence(work, labels):
            preview = '<span class="step-preview">' + ' → '.join(labels) + '</span>'
    return preview, '<small>' + caption + '</small>'


def _work_index(project):
    if len(project['works']) < 4:
        return ''
    groups = {}
    for work in project['works']:
        target = anchor('map-work', _text(project['id']) + '/' + _text(work['id']))
        groups.setdefault(work.get('purpose', ''), []).append(f'<a href="#{target}"><b>{esc(work["id"])}</b>{esc(work["title"])}</a>')
    body = ''.join(('<strong>' + esc(key) + '</strong>' if key else '') +
                   '<nav aria-label="' + esc(key or '프로젝트 안의 업무') + '">' + ''.join(links) + '</nav>'
                   for key, links in sorted(groups.items(), key=lambda item: item[0]!='업무서 기반 처리'))
    return '<details class="map-picker"><summary>업무명으로 바로 이동</summary>' + body + '</details>'


def _notes_html(groups, destinations, sources, backlinks, prefix):
    parts = []
    if len(groups) > 1:
        parts.append('<nav class="map-jump note-topics" aria-label="주제별 후보 찾기">')
        for i, ((_, topic), notes) in enumerate(groups.items(), 1):
            parts.append(f'<a href="#{prefix}-topic-{i}">{esc(topic)} <b>{len(notes)}</b></a>')
        parts.append('</nav>')
    for i, ((kind, topic), notes) in enumerate(groups.items(), 1):
        style = 'memory' if kind == '개인 선호' else 'knowledge'
        parts.append(f'<h4 class="note-group" id="{prefix}-topic-{i}">{esc(topic)} <small>{len(notes)}건</small></h4>')
        parts.append('<ul class="map-notes">')
        for key, candidate in notes:
            parts += ['<li id="', anchor('map-note', key), '" tabindex="-1"><div class="note-heading">',
                      '<strong class="map-ref ', style, '">', kind, ' ', esc(key), '</strong>']
            if candidate.get('category'):
                parts.append('<b>' + esc(candidate['category']) + '</b>')
            parts.append('</div><p>' + esc(candidate['text']) + '</p>')
            if kind == '개인 선호':
                parts.append(_preference_origin(key, candidate, backlinks[key]))
            if candidate.get('detail_context'):
                parts.append('<small class="note-context">' + esc(candidate['detail_context']) + '</small>')
            parts += ['<small>관찰 ', esc(candidate['count']), '회']
            if candidate.get('evidence') or not candidate.get('detail_context'):
                parts.append(' / 근거 ' + _map_refs(candidate, sources))
            parts.append('</small>')
            if key in destinations:
                dest, label = destinations[key]
                parts.append(f'<a class="note-source" href="#{dest}">{label} →</a>')
            if kind != '개인 선호' and backlinks[key]:
                parts.append('<div class="map-back">관련 업무 ')
                parts.append(', '.join('<a href="#' + anchor('map-work', _text(pid) + '/' + _text(work['id']))
                                       + '">' + esc(pid) + ' / ' + esc(work['title']) + '</a>'
                                       for pid, work in backlinks[key]))
                parts.append('</div>')
            parts.append('</li>')
        parts.append('</ul>')
    return ''.join(parts)


def _account_html(data, sessions, knowledge_section, saved, scope, scope_label):
    sources, candidates, backlinks = _map_index(data, sessions)
    projects = data.get('projects', [])
    memory_count = sum(c.get('kind') == 'personal-memory' for c in candidates.values())
    groups, destinations, note_links = _note_index(data, candidates)
    actions = list(_activities(data)) if projects or candidates else []
    views = [project_summary(p) for p in projects]
    panels = [('map-summary', '요약', _overview(data, views, actions, sessions, memory_count, len(candidates)-memory_count, scope_label))]
    if actions or _activity_scope(data):
        lead = _activity_html(actions) or '<h3 id="map-activities">주요 동작</h3><p>독립적인 업무 동작을 확인하지 못했습니다.</p>'
        notes = ' '.join(filter(None, (_activity_scope(data), _skill_coverage(data))))
        panels.append(('map-activities', '주요 동작', lead + ('<p class="muted">' + esc(notes) + '</p>' if notes else '')))
    if projects:
        panels.append(('map-work', '프로젝트별 업무', _projects_html(data, views, sources, candidates)))
    if data.get('logic'):
        panels.append(('decision-index', '판단 근거', ''.join(_logic_report(data['logic'], web=True, note_links=note_links))))
    if 'cases' in data and (data['cases'] or data.get('case_errors')):
        panels.append(('case-index', '처리 이력', _case_html(data, note_links)))
    for kind, target in (('개인 선호', 'map-preferences'), ('업무 지식', 'map-notes')):
        subset = {k:v for k,v in groups.items() if k[0] == kind}
        if not projects and not candidates and not (kind == '업무 지식' and knowledge_section):
            continue
        count = sum(map(len, subset.values()))
        lead, example = NOTE_GUIDE[kind]
        panel = (f'<h3 id="{target}">{kind} 후보 {count}건</h3><p class="section-lead">{lead}</p>'
                 f'<p class="map-example">{example}</p>')
        if subset:
            key = next(iter(subset.values()))[0][0]
            panel += ('<details class="note-help"><summary>후보를 저장하는 방법</summary>'
                      '<p>후보는 개인 저장소에 자동으로 저장하지 않습니다. 내용을 검토한 뒤 이 보고서를 지정하고 '
                      f'“/work-context-catalog 이 보고서의 {esc(key)}을 이 프로젝트에 저장해 줘”처럼 요청하세요.</p></details>')
            panel += _notes_html(subset, destinations, sources, backlinks, target)
        else:
            panel += f'<p class="empty-state">이번 기록에서 명확한 {kind} 후보를 찾지 못했습니다.</p>'
        if kind == '업무 지식':
            panel += knowledge_section
        panels.append((target, kind, panel))
    panels.extend([('saved-work', '저장 기록', saved), ('map-scope', '수집 범위', scope)])
    return _map_panels(panels)


def _projects_html(data, views, sources, candidates):
    from work_decision_view import session_links
    sections, other_count, repeated = _project_sections(data, views)
    parts = ['<h3 id="map-work">프로젝트별 업무 지도</h3>',
             ('<p class="map-example">' + esc(note) + '</p>') if (note := _naming_note(data)) else '',
             ('<p class="section-lead">제목을 눌러 절차와 순서도를 확인하세요. S는 작업, D는 판단, 점선은 돌아갈 단계입니다.</p>'
              if any(view['processes'] for view in views) else
              '<p class="section-lead">여러 단계나 판단이 이어지는 업무를 찾지 못했습니다. 아래에서 개별 요청과 근거를 확인하세요.</p>'),
             _route_nav(data)]
    if repeated:
        parts.append('<details><summary>여러 프로젝트에서 같은 이름으로 요청한 업무</summary>')
        for title, links in repeated:
            parts += ['<p class="map-tags"><b>', esc(title), '</b>']
            for pid, wid in links:
                parts += ['<a href="#', anchor('map-work', pid + '/' + wid), '">', esc(pid), '</a>']
            parts.append('</p>')
        parts.append('</details>')
    other_started = False
    for i, (project, view, works, simple) in enumerate(sections):
        pid = project['id']
        if simple:
            if not other_started:
                parts += [f'<details class="map-other"><summary>단순 요청과 미분류 작업 <b>{other_count}건</b></summary>',
                          '<p id="simple-list">한 번의 조회나 짧은 확인 등 독립적인 절차가 뚜렷하지 않은 업무를 모았습니다. 제목을 누르면 근거가 열립니다.</p>']
                other_started = True
            parts += ['<h4 class="one-off-project">', esc(view['label']), f' <small>{len(works)}건</small></h4>',
                      _work_index(dict(project, works=works))]
        else:
            parts += ['<details class="map-project"', ' open' if i == 0 else '', '><summary>',
                      '<strong>', esc(view['label']), '</strong> ',
                      ('<span class="project-preview">' + esc(view['description']) + '</span> ') if view['description'] else '',
                      '<span>프로세스 ', str(len(works)), '개 / 프로젝트 전체 세션 ', esc(project['sessions']), '개</span></summary>']
        cases = {w['id']: _matched_case(w, data) for w in works}
        previews = [] if simple else [_process_line(w, cases[w['id']]) for w in works]
        common = previews[0][0] if len(previews) > 1 and len({line[0] for line in previews}) == 1 else ''
        if common:
            parts += ['<p class="common-steps">공통 단계 ', common, '</p>']
        for row, work in enumerate(works):
            case = cases[work['id']]
            parts += ['<details class="process-item"><summary><strong>', esc(work['title']), '</strong>',
                      '<small>' + esc(work['id']) + '</small>' if simple else
                      ('' if common else previews[row][0]) + previews[row][1],
                      '</summary><ul class="map-tree">']
            links = []
            for key in work.get('candidates', []):
                if key not in candidates:
                    continue
                candidate = candidates[key]
                style = 'memory' if candidate.get('kind') == 'personal-memory' else 'knowledge'
                links.append('<a class="map-ref ' + style + '" href="#' + anchor('map-note', key)
                             + '">' + _candidate_kind(candidate) + ' ' + esc(key) + '</a>')
            target = anchor('map-work', _text(pid) + '/' + _text(work['id']))
            parts += ['<li id="', target, '" tabindex="-1"><div><small>',
                      '' if simple else esc(work['id']) + ' / ', (esc(work['purpose']) + ' / ') if work.get('purpose') else '',
                      esc(_work_counts(work)), '</small>',
                      (f'<a class="case-shortcut" href="#case-{case[0]}">업무서 순서도와 처리 이력 →'
                       f'<small>{esc(case[1]["summary"])}</small></a>') if case else '',
                      '<div class="map-tags">' + ''.join(links) + '</div>' if links else '',
                      '<details class="map-evidence"><summary>근거와 사용 도구</summary><small>근거 ',
                      _map_refs(work, sources), '</small>']
            if work.get('tools'):
                parts += ['<div class="map-tags">', ''.join('<span>' + esc(t) + '</span>' for t in work['tools']), '</div>']
            if not case and _show_sequence(work, work.get('sequence', [])):
                parts += ['<small>대표 요청 순서 ', ' → '.join(esc(step) for step in work['sequence']), '</small>']
            charts = work.get('flows', [])
            if _brief_work(work, case):
                parts += [_actions_html(work, sources, records_only=True), '</details></div>']
                charts = []
            elif charts and work.get('sop'):
                parts += ['<small>전체 회차의 동작과 근거</small>', _actions_html(work, sources, records_only=True),
                          '</details></div><div class="map-sop map-context"><header><strong>SOP 초안</strong>',
                          '<span>담당자 검토 전</span></header><dl>']
                for label, value in _controls(work['sop'], charts):
                    if value:
                        parts += ['<dt>', label, '</dt><dd>', esc(value), '</dd>']
                parts.append('</dl></div>')
            else:
                parts += ['</details></div><div>', _actions_html(work, sources), '</div>']
            for index, chart in enumerate(charts, 1):
                decisions = chart['decisions']
                suffix = ' / 사례 ' + str(index) if len(charts) > 1 else ''
                refs = _map_refs({'evidence': chart['refs']}, sources) if chart.get('refs') else ''
                parts += ['<details class="map-diagram"' + (' open' if index == 1 and not case and not simple else '') + '>',
                          '<summary>' + ('요청에서 추린 단계' if case else '절차 설명과 업무 순서도') + suffix + '<span>작업 ' + str(len(chart['steps']))
                          + '개 / 판단 ' + str(len(decisions)) + '개</span></summary>',
                          flow_html(chart, f'{target}-{index}', evidence=session_links(chart, data)),
                          '<small class="map-case-refs">사례 근거 ' + refs + '</small>' if refs else '', '</details>']
            parts.append('</li></ul></details>')
        if not simple:
            parts.append('</details>')
    if other_count:
        parts.append('</details>')
    return ''.join(parts)


PANEL_CSS = r"""
.map-head,.map-overview,.process-item>summary,.map-other>summary{display:flex;align-items:center;justify-content:space-between;gap:12px}
.map-head{padding:0 4px 18px}.map-head h1{margin:0;font-size:clamp(25px,3vw,34px)}
.map-head .download{font-size:14px;padding:6px 14px}
.map-jumps{display:flex;gap:4px;background:var(--canvas);padding:7px 0 12px;flex-wrap:wrap}
.map-jumps a{display:flex;justify-content:center;align-items:center;min-height:42px;padding:6px 12px;flex:1 0 auto;
 font-size:15px;line-height:1.4;text-decoration:none;font-weight:600;border-radius:9px;color:#42445f}
.map-jumps a:hover,.map-jumps a:focus-visible{background:#e8e6fa;color:#352683}
.map-shell :is(a,summary):focus-visible{outline:3px solid #6656bb;outline-offset:2px}
.map-panel{padding:clamp(16px,2.5vw,32px);background:white;border-radius:18px;border:1px solid var(--line);min-width:0}
.map-panel>h3:first-child,.map-overview h3{margin:0;font-size:21px}
.map-panel>.report-section{border:none;border-radius:0;box-shadow:none;padding:12px 0}
.map-panel>.report-section h2{font-size:19px}
.map-overview span,.overview-hint,.map-other p{font-size:14px;color:#555f78}
.map-overview{flex-wrap:wrap;gap:4px 14px}
.map-metrics{display:grid;grid-template-columns:repeat(4,1fr);margin:18px 0 24px;background:#f5f5fc;border-radius:12px;padding:14px 0}
.map-metrics>*{font-size:15px;font-weight:500;color:#494c69;padding:4px 22px;line-height:1.5;text-decoration:none}
.map-metrics>*+*{border-left:1px solid #d9daee}
.map-metrics b{display:block;font-size:28px;color:#272344;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.map-metrics a:hover b,.process-list a:hover strong{color:#5541b9;text-decoration:underline}
.map-review,.process-list a{display:flex;align-items:center;gap:14px;line-height:1.65;text-decoration:none;padding:14px 4px}
.map-review{border-top:1px solid var(--line)}.map-review strong,.process-list strong{font-size:16px;color:#242845}
.map-review em{display:inline-block;margin-left:10px;color:var(--ink-state);background:var(--state-bg);padding:2px 9px;font-size:14px;font-style:normal;font-weight:700;border-radius:6px}
.map-review span{color:#525971;flex:1;font-size:14px}
.map-review b,.process-list b{margin-left:auto;font-size:14px;font-weight:600}
.process-list{border-bottom:1px solid var(--line)}.process-list a{border-top:1px solid var(--line)}
.process-list a>span:first-child{color:#514290;background:#efedff;border-radius:6px;padding:2px 8px;font-weight:600;font-size:14px}
.map-shell .step-preview{font-size:14px;font-weight:500;color:#41398a;background:#f4f4fe;border-radius:6px;padding:3px 10px}
.process-item>summary strong{font-size:16px}
.map-shell .case-shortcut{display:block;color:#463497;font-size:16px;font-weight:700;background:#eeedff;text-decoration:none;margin-top:10px;padding:12px 16px;border-radius:10px}
.map-shell .case-shortcut small{color:#41416e;font-size:14px}
.map-shell .case-shortcut:hover{background:#e3e2fb}
.map-shell .map-tree>li:target{outline-offset:5px}
.process-list small,.process-item summary small{color:#545b73;font-size:14px}
.map-shell .map-project{padding:0;border-bottom:1px solid var(--line)}
.map-project>summary strong{color:#453590;margin-right:8px}
.map-project[open]>summary .project-preview{display:none}
.map-project .common-steps{font-size:14px;color:#454867;margin:4px 0 16px;line-height:2}
.process-item,.map-other{padding:0 16px;border:1px solid var(--line);border-radius:10px;margin:10px 0;background:white}
.map-other{background:#f7f8fb;border:1px dashed #c7ccda}.map-other>summary{color:#545d79;font-size:15px}
.map-other{margin-top:22px}.one-off-project{margin:20px 0 8px;color:#343856}.one-off-project small{margin-left:6px}
#simple-list{scroll-margin-top:70px}.map-other .process-item>summary{font-size:15px;padding:10px 0}
.preference-origin,.map-example{font-size:14px;line-height:1.65;padding:10px 14px;border-radius:8px;margin:10px 0 14px}
.preference-origin{background:#f5f3fd;color:#493b7e}.preference-origin span{display:block;margin-top:3px;overflow-wrap:anywhere}
.preference-origin a{font-weight:650;color:#473396;text-underline-offset:3px}
.map-example{background:#f3f7fa;color:#475674;border-left:3px solid #b6c7dd}
.process-item>summary,.map-other>summary{padding:13px 0;line-height:1.6}
.process-item>summary::after,.map-other>summary::after{content:'＋';font-size:17px;color:#52468f}
.process-item[open]>summary::after,.map-other[open]>summary::after{content:'−'}
.process-item>summary small,.map-other>summary b{margin-left:auto}
.process-item>summary:hover,.map-other>summary:hover{color:#453590}
.process-item>.map-tree{padding-left:0}.process-item>.map-tree>li::before,.process-item>.map-tree>li::after{display:none}
.process-item .map-tree>li{border:none;padding:8px 0;scroll-margin-top:118px}
.process-item .map-tree>li>div:only-child{grid-column:1/-1}
.flow-reasons li details{font-size:14px;overflow-wrap:anywhere;color:var(--muted)}
.flow-reasons{padding:10px 0}.flow-reasons ul{max-height:22rem;overflow:auto;padding-left:22px}
@media screen and (min-width:1024px){
 html:has(.map-jumps){scroll-padding-top:84px;scroll-behavior:auto}
 .map-jumps{position:sticky;top:0;z-index:6}.map-jumps a{font-size:clamp(14px,1.2vw,16px);padding-inline:7px}
}
@media screen and (max-width:1023px){
 .map-jumps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));background:#ebebf4;padding:4px;border-radius:12px;margin-bottom:12px}
 .map-jumps a{font-size:14px;padding:5px 1px;letter-spacing:-.03em}
}
@media screen and (max-width:700px){
 .map-metrics{grid-template-columns:1fr 1fr;padding:8px 0}.map-metrics>*{font-size:14px;padding:7px 14px}
 .map-metrics b{font-size:23px}.map-metrics>:nth-child(3){border:none}
 .map-review,.process-list a,.process-item>summary{flex-wrap:wrap;gap:4px 9px}
 .map-review em{display:inline-block;margin-left:10px;color:var(--ink-state);background:var(--state-bg);padding:2px 9px;font-size:14px;font-style:normal;font-weight:700;border-radius:6px}
.map-review span{order:3;flex-basis:100%}.process-list small{flex-basis:100%}
 .process-list b{font-size:13px}.process-list .step-preview,.process-item .step-preview{order:4;text-align:center;flex-basis:100%}
 .map-review em{margin:3px 2px}.map-shell .case-shortcut{padding:8px}
 .map-head .download{padding:5px 8px;font-size:13px}.map-head{padding-bottom:8px}
 .process-item>summary{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px}
 .process-item>summary small{grid-column:1;margin:0}.process-item>summary::after{grid-column:2;grid-row:1}
 .process-item>summary .step-preview{grid-column:1/-1}
 .process-list a{display:grid;grid-template-columns:auto 1fr auto}.process-list small{grid-column:1/3}
 .process-list .step-preview{grid-column:1/-1}
 .process-item,.map-other{padding:0 10px}.map-other .process-item{padding:0 6px}
 .map-project>summary span{display:block;margin:4px 0 0}
}
@supports selector(:has(:target)){
 @media screen{
  .map-shell>.map-panel:not(.slot-0):not(:has(:target)),
  .map-shell:has(>.map-panel:not(.slot-0) :target)>.slot-0{display:none}
  .map-panel>:first-child{scroll-margin-top:32px}
 }
}
@media print{.map-head .download,.map-jumps{display:none}.map-panel{padding:10px 0;border:0}.flow-reasons ul{max-height:none}}
"""


MAP_CSS = r"""
.logic-audit{margin:18px 0 26px;border-top:1px solid #dbe0ef;padding-top:16px;overflow-wrap:anywhere}
.logic-audit h4{font-size:20px;display:inline;margin-right:18px}.logic-counts{display:inline-block;color:#475674;font-weight:600}
.logic-quote{font-size:15px;line-height:1.55;color:#263b64;background:#f4f7ff;padding:9px 14px;border-left:3px solid #657ab5;margin:8px 0}
.logic-row{margin:8px 0;padding:12px 17px;border-left:4px solid #347867;background:#f3f9f7;border-radius:4px;color:#1d4b40;line-height:1.65}
.logic-row.logic-different{border-color:#b13751;background:#fff3f5;color:#812840}
.logic-row.logic-unknown{border-color:#a96315;background:#fff8ed;color:#824812}
.logic-row p,.logic-row details{font-size:14px;margin:4px 0 0;color:inherit}
.logic-row .logic-change{font:600 16px/1.5 Consolas,monospace;color:inherit}
.logic-row summary{cursor:pointer;min-height:24px}
@media(min-width:850px){.logic-audit .logic-match{display:flex;justify-content:space-between;flex-wrap:wrap;align-items:center}.logic-match details:not([open]){margin:0}}
@media print{.logic-row{break-inside:avoid}}
.case-links{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,248px),1fr));gap:12px;margin:18px 0}
.case-links a{display:grid;gap:6px;padding:15px 18px;font-size:14px;color:#48536d;border:1px solid #d7dcf0;border-radius:10px;text-decoration:none;background:#f7f8fd;overflow-wrap:anywhere}
.case-links a:hover,.case-links a:focus-visible{border-color:#5845ad;background:#efedff}
.case-links strong{font-size:17px;color:#463596}
.case-report{border-top:1px solid #d7ddeb;padding:8px 0 24px;scroll-margin:12px}
.case-report .map-meta{margin:14px 0}
.case-report .wf-step strong{font-size:14px;line-height:1.55}
.case-report .quick-link{display:inline-block;margin-top:14px}
.account-map{line-height:1.65}.account-map h2{margin-bottom:10px}
.map-warning{padding:10px 14px;background:#fff5df;color:#704600;border-radius:8px;font-size:14px}
.map-meta,.map-tags{display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px}
.map-meta{font-size:14px;margin:0 0 8px}.map-meta b{font-variant-numeric:tabular-nums}
.map-project{padding:0}.map-project>summary{padding:14px 6px;font-size:16px}
.map-project>summary span{display:inline-block;margin-left:12px;font-size:13px;color:var(--muted);font-weight:400}
.map-tree,.map-notes{padding:0;list-style:none;margin:0}
.map-tree{padding-left:28px;margin:0 0 14px}
.map-tree>li{position:relative;display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:26px;padding:14px 16px}
.map-tree>li,.map-notes>li{border:1px solid var(--line);border-radius:12px;scroll-margin-top:28px;break-inside:avoid}
.map-tree>li+li{margin-top:10px}
.map-tree>li::before,.map-tree>li::after{content:'';position:absolute;left:-19px;border-left:2px solid #c5c1df}
.map-tree>li::before{top:-12px;height:calc(50% + 11px);width:18px;border-bottom:2px solid #c5c1df;border-radius:0 0 0 7px}
.map-tree>li:not(:last-child)::after{top:50%;bottom:-2px}
.map-tree>li>div{min-width:0}
.map-tree .map-diagram{grid-column:1/-1;min-width:0;border-top:1px solid var(--line);padding:10px 0 0;margin:0}
.map-diagram>summary{font-size:15px;color:var(--accent);font-weight:700}
.map-diagram>summary span{display:inline-block;margin-left:12px;color:#565c72;font-size:13px;font-weight:500}
.map-tree .map-context dl{grid-template-columns:6.3em minmax(0,1fr);font-size:14px;margin:7px 0 0}
.map-case-refs{border-top:1px solid var(--line);padding-top:10px;margin-top:14px}
.map-tree>li>div:first-child>strong{display:block;font-size:20px;line-height:1.45;margin-bottom:4px}
.map-tree>li{row-gap:16px;padding:20px}
@media(min-width:1121px){body:has(.account-map) main{max-width:1320px}}
.map-activities,.map-actions{list-style:none;padding:0;margin:0}
.map-activities>li{display:grid;grid-template-columns:minmax(0,2fr) minmax(160px,1fr) minmax(0,1fr);align-items:center;gap:12px;border-top:1px solid var(--line);padding:12px 4px}
.map-activities strong{font-size:16px}.map-frequency{font-variant-numeric:tabular-nums}.map-frequency b{color:var(--accent);font-size:17px}
.map-jump{display:flex;gap:6px;flex-wrap:wrap}.map-jump a{font-size:13px;background:#f4f2ff;border-radius:5px;padding:4px 8px;text-decoration:none}
.map-jump a:hover{background:#eae7ff;text-decoration:underline}
.map-route-nav .map-jump{display:flex;flex-wrap:wrap;gap:7px}
.map-route-nav .map-jump a{font-size:14px;padding:6px 10px;word-break:keep-all;overflow-wrap:anywhere}
.map-route-nav details{margin-top:8px;border:none;padding:0}
.map-route-nav summary{margin-bottom:8px}
.map-actions>li+li{border-top:1px solid var(--line);margin-top:8px;padding-top:8px}
.map-actions span{font-weight:600}.map-hints{padding:8px 12px;border-left:3px solid #d9be80;background:#fffaed;font-size:14px}
.map-actions+.map-hints{margin-top:10px}.map-tree .map-hints b{color:#775213}
.map-sop{overflow-wrap:anywhere;font-size:15px;line-height:1.55}
.map-sop header,.map-sop li>div{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 10px;justify-content:space-between}
.map-sop header>strong{color:var(--accent)}.map-sop span{font-size:13px;color:#514290;background:#efedff;border-radius:5px;padding:2px 7px}
.map-sop header span{background:#fff4dc;color:#714708}
.map-sop dl{display:grid;grid-template-columns:5.1em minmax(0,1fr);gap:5px 8px;margin:12px 0}
.map-sop dt{color:var(--muted)}.map-sop dd{margin:0}
.map-sop ol{margin:0;padding:0 10px 0 36px;background:#f7f7fb;border-radius:8px}
.map-sop li{padding:9px 0}.map-sop li+li{border-top:1px solid var(--line)}
.map-sop li::marker{font-weight:700;color:var(--accent)}.map-sop li strong{font-size:15px}
.map-sop p{font-size:14px;color:var(--muted);margin:8px 0 0}.map-sop+*{margin-top:12px}
.map-evidence{padding:6px 0 0;border:none}.map-evidence summary{font-size:13px;color:var(--accent)}
.map-tree b,.account-map small{display:block;font-size:13px;color:var(--muted);font-weight:500}
.map-tree strong{font-size:16px}.map-tags{gap:5px;margin-top:5px;color:var(--muted);font-size:13px}
.map-tags span,.map-ref{display:inline-block;padding:3px 8px;border-radius:6px;max-width:100%;font-size:13px}
.map-tags span{background:#f2f3f7;color:#464d66}.map-ref.memory{color:#514290;background:#efedff}.map-ref.knowledge{color:#116557;background:#e2f6ee}
.map-ref{text-underline-offset:2px}.map-tree>li:target,.map-notes>li:target{outline:2px solid var(--accent);background:#faf9ff}
.account-map h3{margin-top:22px;font-size:18px}.map-notes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.map-notes>li{padding:16px}.map-notes p{font-size:15px;margin:8px 0}.map-back{margin-top:8px;font-size:13px}
@media(max-width:720px){.map-tree{padding-left:18px}.map-tree>li{grid-template-columns:minmax(0,1fr);gap:12px;padding:12px}.map-tree>li::before,.map-tree>li::after{left:-14px}.map-tree>li::before{width:13px}.map-notes{grid-template-columns:1fr}.map-tags a,.map-jump a{padding:7px 10px}.map-project>summary span{margin-left:6px}.map-activities>li{grid-template-columns:minmax(0,1fr);gap:4px}.map-frequency{display:flex;flex-wrap:wrap;gap:0 5px;align-items:baseline}.map-frequency small{margin-left:5px}}
"""


CSS = r"""
/* AX Workspace guide: calm paper surfaces, purple links, Korean reading rhythm. */
:root{color-scheme:light;--ink:#292d42;--muted:#626a80;--accent:#6257be;--line:#e0e2e7;--paper:#fff;--canvas:#f6f6f7}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:24px}
body{margin:0;background:var(--canvas);color:var(--ink);font:15px/1.85 'Noto Sans KR','Malgun Gothic',sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1120px;margin:auto;padding:40px 32px 72px;min-width:0}
a{color:var(--accent);text-underline-offset:4px}
h1,h2,h3,h4{line-height:1.45;letter-spacing:-.035em}
h1{font-size:clamp(28px,3.7vw,38px);margin:14px 0 12px;text-wrap:balance}
h2{font-size:25px;margin:0 0 16px}h3{font-size:21px;margin:12px 0 6px}h4{font-size:15px;margin:12px 0 8px}
p{margin:12px 0}.muted,small{color:var(--muted)}small{font-size:12px;line-height:1.8}
.hero{padding:0 4px 10px}.hero-brand{display:flex;align-items:center;gap:10px}
.brand-mark{display:grid;place-items:center;width:34px;height:34px;border-radius:11px;background:var(--accent);color:#fff;font-weight:700;font-size:13px;box-shadow:0 3px 10px #6257be20}
.eyebrow{font-size:11px;letter-spacing:.13em;color:var(--accent);font-weight:700}.lead{color:var(--muted);font-size:16px}
section{scroll-margin-top:24px;margin-top:28px;min-width:0}
.quick-start{background:var(--paper);border:1px solid var(--line);border-radius:22px;padding:25px 26px 20px;margin-top:18px}
.quick-heading{display:flex;align-items:baseline;justify-content:space-between;gap:12px 24px;flex-wrap:wrap;margin-bottom:18px}
.quick-heading h2{font-size:21px;margin:0}.quick-heading p{margin:0;font-size:12px;color:var(--muted)}
.quick-steps{list-style:none;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px;padding:0;margin:0}
.quick-steps>li{margin:0;min-width:0;padding:17px 18px;border:1px solid var(--line);border-radius:15px;background:white}
.quick-steps h3{display:flex;align-items:center;gap:9px;font-size:14px;margin:0 0 12px}
.step-number{display:grid;place-items:center;flex:none;width:26px;height:26px;border-radius:8px;background:#f0f0f3;color:var(--accent);font-size:12px;font-weight:700}
.quick-steps p{font-size:13px;margin:10px 0}.quick-steps small{font-size:11px;display:block;margin-top:9px}
.quick-link,.download{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);background:white;color:var(--accent);padding:4px 10px;border-radius:8px;text-decoration:none;font-size:12px;font-weight:600}
.quick-link:hover,.download:hover{background:#f8f7fc;border-color:#c8c3e5}
.overview-counts{display:flex;flex-wrap:wrap;gap:6px 20px;margin:16px 0 0;padding:0;list-style:none;font-size:12px;color:var(--muted)}
.overview-counts li{margin:0}.overview-counts strong{color:var(--ink);font-weight:600}
.guide-nav{margin:20px 0 28px;padding:0 18px;border:1px solid var(--line);border-radius:15px;background:white}
.guide-nav>summary{padding:13px 0;color:var(--accent);font-size:13px}
.guide-nav nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px 22px;padding:0 0 16px}
.guide-nav nav a{display:flex;gap:7px;align-items:center;font-size:12px;text-decoration:none;padding:5px 0;min-width:0}
.guide-nav nav a::before{content:'\2197';color:#9991bd;flex:none}
.card{background:var(--paper);border:1px solid var(--line);border-radius:20px;padding:28px}
.report-section>h2{display:flex;align-items:center;gap:12px}
.report-section>h2::before{content:'';display:block;flex:none;width:4px;height:24px;background:#c4c3cd;border-radius:4px}
.section-lead{color:var(--muted);margin:0 0 20px;font-size:14px}
.knowledge-counts{display:flex;flex-wrap:wrap;gap:5px 18px;padding:0;margin:0 0 22px;color:var(--muted);font-size:12px;list-style:none}
.knowledge-counts li{margin:0}
.knowledge-work{border:1px solid var(--line);border-radius:15px;padding:21px;margin-top:16px;overflow-wrap:anywhere}
.knowledge-work h3{margin:0 0 16px;font-size:19px}.knowledge-work h4{font-size:13px;margin:0 0 8px}
.knowledge-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.knowledge-field{min-width:0;padding:14px 16px;background:#f9f9fb;border:1px solid var(--line);border-radius:12px}
.knowledge-field ul,.knowledge-field ol{margin:0;padding-left:20px}.knowledge-field li{margin:0;padding:6px 0}
.knowledge-field li+li{border-top:1px solid var(--line)}
.knowledge-field p{font-size:13px;margin:0 0 5px}.knowledge-field li:last-child{padding-bottom:0}
.knowledge-citations{display:flex;align-items:center;flex-wrap:wrap;gap:4px 7px}
.knowledge-badge,.knowledge-ref{font-size:11px;padding:1px 6px;border-radius:5px}
.knowledge-badge{background:#eeedf8;color:#5d538e}
.knowledge-badge.documented{background:#eeeff2;color:#53576a}
.knowledge-badge.proposed{background:#f9f1e3;color:#745723}
.knowledge-ref{border:1px solid #dad6eb;text-decoration:none}
.knowledge-ref:hover{background:#efedf8}
.knowledge-missing{color:var(--muted)}.knowledge-missing strong{margin-right:5px}
.knowledge-gaps{margin-top:15px;padding:12px 15px;background:#fdf9f0;border:1px solid #eee2cc;border-radius:10px}
.knowledge-gaps ul{margin:0;padding-left:20px;color:#695738;font-size:12px}.knowledge-gaps li{margin:2px 0}
.knowledge-sources{margin-top:15px;padding:12px 0 0}.knowledge-sources ul{list-style:none;margin:8px 0 0;padding:0}
.knowledge-sources li{display:grid;grid-template-columns:60px minmax(0,1fr);gap:2px 8px;margin:0;padding:7px;border-radius:6px;font-size:12px;scroll-margin-top:24px}
.knowledge-sources li:target{outline:2px solid var(--accent);background:#f0edf9}
.knowledge-sources small{grid-column:2;color:var(--muted);font-size:11px}.knowledge-sources strong{color:var(--accent)}
.knowledge-sources span{font-weight:600}
.work-flow-board{margin:0 0 14px;border:1px solid var(--line);border-radius:12px;padding:13px 16px;background:#f9f9fc}
.work-flow-board>.work-flow-body{display:grid;gap:13px;margin-top:13px}
.work-flow-lane,.work-flow-detached{min-width:0;border:1px solid var(--line);border-radius:10px;background:#fff;padding:13px}
.work-flow-lane.observed{--flow-color:#6257be;--flow-tint:#f5f2ff}
.work-flow-lane.documented{--flow-color:#585d71;--flow-tint:#f3f4f7}
.work-flow-lane.proposed{--flow-color:#82611e;--flow-tint:#fcf8ef}
.work-flow-lane h4{color:var(--flow-color)}
.work-flow-steps,.work-flow-paths,.work-domain-rules{list-style:none;margin:0;padding:0}
.work-flow-steps{display:grid;gap:20px}
.work-flow-steps.with-branches{padding-left:13px}
.work-flow-entry{position:relative;margin:0;min-width:0}
.work-flow-steps.with-branches>.work-flow-entry{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.65fr);gap:22px;align-items:start}
.work-flow-steps.with-branches>.work-flow-entry:not(:last-child)::after{position:absolute;content:'';left:-9px;top:10px;bottom:-20px;border-left:1px solid var(--flow-color);opacity:.45}
.work-flow-step{position:relative;min-width:0;border:1px solid var(--line);border-left:3px solid var(--flow-color);border-radius:9px;padding:10px 12px;background:var(--flow-tint);scroll-margin-top:35px}
.work-flow-step:target{outline:2px solid var(--accent);outline-offset:1px}
.work-flow-entry+.work-flow-entry::before{position:absolute;content:'↓';font-size:15px;line-height:18px;font-weight:700;left:17px;top:-21px;color:var(--flow-color)}
.work-flow-steps.with-branches>.work-flow-entry+.work-flow-entry::before{left:-13px;background:#fff;z-index:1}
.work-flow-index{font-size:11px;color:var(--flow-color);font-weight:700}
.work-flow-step p,.work-flow-decision p,.work-flow-path p,.work-domain p{font-size:13px;line-height:1.55;margin:3px 0 7px;color:var(--ink)}
.work-flow-attached{position:relative;display:grid;gap:10px;min-width:0}
.work-flow-attached::before{position:absolute;content:'→';font-weight:700;font-size:15px;left:-19px;top:11px;color:var(--flow-color)}
.work-flow-branch{background:#fff;border:1px solid var(--line);border-radius:9px;min-width:0;overflow-wrap:anywhere}
.work-flow-decision{padding:9px 11px;background:#f5f3fa;border-radius:8px 8px 0 0}
.work-flow-decision>div:first-child{font-size:11px;font-weight:700;color:#5f5489}
.work-flow-decision>div>span[aria-hidden]{font-size:9px}
.work-flow-paths{display:grid;gap:7px;margin:0 10px 9px;padding-top:9px;border-left:1px solid #9991b1}
.work-flow-path{position:relative;margin:0 0 0 8px;min-width:0;border:1px solid var(--line);border-left:2px solid #9991b1;border-radius:7px;background:#faf9fc;padding:7px 9px}
.work-flow-path::before{content:'';position:absolute;left:-10px;top:12px;width:8px;border-top:1px solid #9991b1}
.work-flow-path>strong,.work-flow-destination{font-size:11px;color:#595276}
.work-flow-branch>.knowledge-missing{margin:5px 10px 8px}
.work-flow-detached{border-style:dashed}
.work-flow-detached-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:8px}
.work-domain-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:10px}
.work-domain{min-width:0;margin:0;padding:13px 15px;border:1px solid var(--line);border-radius:12px;background:#f9f9fb}
.work-domain-terms{margin:0}
.work-domain-terms>div,.work-domain-rules>li{border-top:1px solid var(--line);padding:9px 0;margin:0}
.work-domain-terms dt,.work-domain-rules strong{font-size:12px;font-weight:700;color:#544b79}
.work-domain-terms dd{margin:0}.work-domain-terms small{font-size:11px;color:#82611e}
.workflow-card{margin-top:20px;min-width:0;padding:22px;border-radius:15px}
.flow-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}.flow-heading>div:first-child{min-width:0}
.badges{display:flex;flex-wrap:wrap;gap:7px}.badge{display:inline-block;padding:3px 9px;border:1px solid #e1ddf0;background:#f8f7fc;color:var(--accent);border-radius:8px;font-size:11px}
.badge.caution{color:#8c5e29;background:#fffaf0;border-color:#eee0c7}
.frequency{text-align:right;flex:none}.frequency strong{display:block;font-size:24px;color:var(--accent);line-height:1.5}.frequency span{font-size:11px;color:var(--muted)}
.flow-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;border-bottom:1px solid var(--line);padding:0 0 20px;margin:20px 0 24px}
.flow-summary>div{min-width:0}.flow-summary span{display:block;font-size:11px;color:var(--muted);margin-bottom:6px}.flow-summary b{font-size:13px;font-weight:600}
.flow-label{font-size:15px;margin:0}.flow-caption{font-size:12px;color:var(--muted);margin:5px 0 17px}
.workflow-steps{list-style:none;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:28px 20px;padding:0;margin:0 0 28px}
.workflow-step{position:relative;margin:0;padding:17px 16px;min-width:0;border:1px solid var(--line);border-radius:13px;background:white}
.workflow-step h4{margin:12px 0 7px;font-size:14px}.workflow-step p{font-size:13px;margin:0 0 7px}.workflow-step small{font-size:11px}
.workflow-step:not(:last-child)::after{content:'→';position:absolute;right:-17px;top:50%;color:#928bb8}
.workflow-step:nth-child(4n):not(:last-child)::after{content:'다음 줄 ↓';font-size:10px;top:auto;right:0;bottom:-24px}
.workflow-step:nth-child(4n+1):last-child{grid-column:span 4}.workflow-step:nth-child(4n+2):last-child{grid-column:span 3}.workflow-step:nth-child(4n+3):last-child{grid-column:span 2}
details{border-top:1px solid var(--line);padding:15px 13px}summary{cursor:pointer;font-weight:600;font-size:14px}
details[open]>summary{color:var(--accent)}details p{color:var(--muted);font-size:13px}
.summary-count{display:inline-block;font-size:11px;font-weight:400;margin-left:12px;color:var(--muted)}
.episode{margin:14px 0 0;padding:14px 16px;border:1px solid var(--line);border-radius:12px;background:white}.episode>summary{font-size:13px}.evidence-line{font-size:11px}
.table{max-height:520px;max-width:100%;overflow:auto;border:1px solid var(--line);border-radius:13px;margin:16px 0;background:white;scrollbar-color:#b5b1ce #f3f3f7;scrollbar-width:thin}
table{width:100%;min-width:860px;table-layout:fixed;border-collapse:collapse;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:13px 14px;border-bottom:1px solid #e6e7ec;word-break:keep-all;overflow-wrap:break-word}
th{position:sticky;top:0;z-index:1;background:#f4f4f6;color:#525c77;font-size:12px;box-shadow:0 1px 0 var(--line)}
th:nth-child(1){width:27%}th:nth-child(2){width:16%}th:nth-child(3){width:27%}th:nth-child(4){width:30%}
td small,td code{display:block;margin-top:5px}tbody tr:nth-child(even){background:#fafafa}tbody tr:hover{background:#f5f3fc}tbody tr:last-child td{border-bottom:0}
code{font:inherit;font-size:12px;color:#56536c;word-break:normal;overflow-wrap:anywhere}
.execution-table table{min-width:1080px}.execution-table th:nth-child(1){width:6%}.execution-table th:nth-child(2){width:40%}.execution-table th:nth-child(3){width:16%}.execution-table th:nth-child(4){width:12%}.execution-table th:nth-child(5){width:26%}.execution-table td small{font-size:11px}.execution-table td strong{font-size:13px;font-weight:500;line-height:1.85}.purpose-basis{color:var(--accent)}
.ordinal{font-variant-numeric:tabular-nums;color:var(--accent);font-weight:700}.status{display:inline-block;font-size:11px;border-radius:8px;background:#eeedf2;padding:3px 7px;white-space:nowrap}
.status.error{background:#f9ebe8;color:#924b42}.status.returned{background:#eeedf8;color:#5d538e}.status.unconfirmed{color:#646879}
.domain-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.domain-item{min-width:0;border:1px solid var(--line);border-radius:12px;padding:17px}.domain-item:last-child:nth-child(odd){grid-column:1/-1}.domain-item h4{margin:0}.domain-item p{margin:8px 0;font-size:13px}.domain-item small{font-size:11px}
.note{background:white;border:1px solid var(--line);border-left:3px solid #b7bbc6;padding:14px 17px;border-radius:12px;margin-top:18px;color:var(--muted);font-size:13px}
.empty-state{padding:18px;border:1px dashed #d6d4df;border-radius:12px;background:#fafafb;color:var(--muted);font-size:13px}
.excluded-list{padding:0;list-style:none;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.excluded-list>li{border:1px solid var(--line);border-radius:12px;padding:13px 16px;font-size:13px;min-width:0}.excluded-list>li:last-child:nth-child(odd){grid-column:1/-1}.excluded-list b{margin-left:10px}.excluded-list details{padding-bottom:0;margin-top:8px}
.roots{display:flex;flex-wrap:wrap;gap:10px}.root{flex:1 1 200px;min-width:0;padding:15px;border:1px solid var(--line);border-radius:12px;font-size:13px}.root span{display:block;font-size:12px;color:var(--muted)}.table-hint{font-size:12px;color:var(--muted)}
ul{padding-left:22px}li{margin:7px 0}li::marker{color:#8580a7}.flow-evidence code{display:inline}.flow-evidence p{font-size:12px}
.asset-row:target,tr:target{background:#f0edf9;outline:2px solid var(--accent);outline-offset:-2px;scroll-margin-top:55px}
footer{margin-top:36px;padding:20px 4px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}footer pre{white-space:pre-wrap;font:inherit}
a:focus-visible,summary:focus-visible,.table:focus-visible{outline:3px solid var(--accent);outline-offset:4px}
@media(max-width:900px){main{padding:28px 22px 55px}.card{padding:22px}.quick-steps{grid-template-columns:1fr}.quick-steps>li{padding:16px 18px}.guide-nav nav{grid-template-columns:repeat(2,minmax(0,1fr))}.workflow-steps{grid-template-columns:repeat(2,minmax(0,1fr))}.workflow-step:nth-child(n):last-child{grid-column:span 1}.workflow-step:nth-child(2n+1):last-child{grid-column:span 2}.workflow-step:nth-child(2n):not(:last-child)::after{content:'다음 줄 ↓';font-size:10px;top:auto;right:0;bottom:-24px}.flow-summary{gap:13px}}
@media(max-width:620px){body{font-size:14px}main{padding:22px 15px 45px}h1{font-size:27px}h2{font-size:22px}h3{font-size:20px}.lead{font-size:14px}.card,.quick-start{padding:20px 17px;border-radius:17px}.workflow-card{padding:17px 12px}.flow-heading{gap:8px}.frequency strong{font-size:23px}.flow-summary{grid-template-columns:1fr;gap:12px}.flow-summary>div{display:grid;grid-template-columns:100px minmax(0,1fr);gap:10px}.flow-summary span{margin:0}.workflow-steps{grid-template-columns:minmax(0,1fr);gap:25px}.workflow-step:nth-child(n):last-child{grid-column:span 1}.workflow-step:not(:last-child)::after,.workflow-step:nth-child(4n):not(:last-child)::after,.workflow-step:nth-child(2n):not(:last-child)::after{content:'↓';font-size:16px;right:50%;top:auto;bottom:-24px}.workflow-step{padding:15px;display:grid;grid-template-columns:26px minmax(0,1fr);column-gap:12px}.workflow-step h4{margin:3px 0 6px}.workflow-step p,.workflow-step small{grid-column:2}.workflow-step p{margin-bottom:3px}.domain-grid,.excluded-list{grid-template-columns:1fr}.episode{padding:12px 10px}.table{max-height:420px}.summary-count{display:block;margin-left:0}.guide-nav nav{gap:6px 12px}.overview-counts{gap:6px 14px}.workflow-card details{padding:14px 0}section{margin-top:26px}}
@media(max-width:670px){.knowledge-grid{grid-template-columns:1fr}.knowledge-work{padding:14px 12px}.knowledge-field{padding:12px}.knowledge-counts{gap:3px 12px}}
@media(max-width:670px){.work-domain-grid{grid-template-columns:1fr}.work-domain{margin:0}.work-flow-board,.work-flow-lane,.work-flow-detached{padding:10px}.work-flow-steps.with-branches>.work-flow-entry{grid-template-columns:minmax(0,1fr);gap:8px}.work-flow-attached{padding-left:12px;margin-left:10px;border-left:1px dotted var(--flow-color)}.work-flow-attached::before{content:'↓';left:-5px;top:-9px;background:white;font-size:12px}.work-flow-entry+.work-flow-entry::before{left:11px}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
@media print{body{background:white;font-size:10pt}main{padding:0;max-width:none}.quick-start,.guide-nav{display:none}.card{break-inside:avoid}.table{max-height:none;overflow:visible}table,.execution-table table{min-width:0;table-layout:auto}th{position:static}th,td{font-size:9px;padding:6px}h2,h3{break-after:avoid}details{display:block}.workflow-steps{grid-template-columns:repeat(2,minmax(0,1fr))}.domain-grid{display:block}a{color:inherit}}
"""


def render_report(report, *, markdown_text=None):
    font = Path(__file__).resolve().parents[1] / 'assets/NotoSansKR-Variable.woff'
    font_css, font_license = '', ''
    if font.is_file():
        license_file = font.with_name('OFL.txt')
        if not license_file.is_file():
            raise ValueError('Bundled font license missing')
        font_css = "@font-face{font-family:'Noto Sans KR';font-style:normal;font-weight:100 900;src:url(data:font/woff;base64," + base64.b64encode(font.read_bytes()).decode() + ") format('woff')}"
        font_license = '<details><summary>글꼴 라이선스</summary><pre>' + esc(license_file.read_text(encoding='utf-8')) + '</pre></details>'

    analysis = report.get('work_analysis', {})
    knowledge = report.get('knowledge_analysis')
    assets, sessions = report.get('assets', []), report.get('sessions', [])
    counts, coverage = report.get('summary', {}), report.get('coverage', {})
    if markdown_text is None:
        markdown_text = render_markdown(report)
    markdown = base64.b64encode(markdown_text.encode('utf-8')).decode()
    definitions_index = definition_index(assets)
    flows = ''.join(_flow_html(flow, assets, definitions_index, _agent_label(report)) for flow in analysis.get('workflows', []))
    excluded = ''.join('<li>' + esc(EXCLUDED.get(reason, reason)) + '<b>' + str(count) + '</b><details><summary>관련 세션 확인</summary><p>' + ', '.join(_source_link(s) for s in analysis.get('excluded_sources', {}).get(reason, [])) + '</p></details></li>' for reason, count in analysis.get('excluded_candidates', {}).items())
    pending = [f for f in analysis.get('deferred_work', []) if f.get('selection_reason') != 'no_save_evidence']
    ordinary_count = len(analysis.get('deferred_work', [])) - len(pending)
    deferred = ''.join('<tr><td>' + esc(f.get('title')) + '</td><td>' + esc(_deferred_reason(f)) + '</td><td>' + str(f.get('occurrences', 0)) + '</td><td>' + _source_link(f.get('representative_session')) + '</td></tr>' for f in pending)
    rows = ''.join('<tr class="asset-row" id="' + anchor('asset', a.get('id')) + '"><td><strong>' + esc(a.get('title')) + '</strong><small>' + esc(a.get('description')) + '</small></td><td>' + esc(KINDS.get(a.get('kind'), '참고 문서')) + '</td><td>' + esc(', '.join(a.get('topics', []))) + '</td><td>' + '<br>'.join('<code>' + esc(o) + '</code>' for o in _origins(a)) + '</td></tr>' for a in assets)
    topics, selected = _topic_summary(report)
    topic_rows = ''.join('<tr><td>' + esc(t) + '</td><td>' + str(c['total']) + '</td><td>' + str(c['selected']) + '</td><td>' + str(c['total'] - c['selected']) + '</td></tr>' for t, c in topics)
    session_rows = ''.join('<tr id="' + anchor('session', s.get('id')) + '"><td>' + esc(_text(s.get('id'))[:12]) + '</td><td>' + esc(', '.join(normalized_topics(s.get('topics')))) + '</td><td>' + ('저장 기록 연결' if s.get('id') in selected else '유형만 분류') + '</td><td>' + '<br>'.join(esc(o) for o in _origins(s)) + '</td></tr>' for s in sessions)
    roots = ''.join('<div class="root"><b>' + esc(r.get('id')) + '</b><span>' + esc({'project': '프로젝트', 'profile': '개인 AI 설정', 'state': '관리형 상태 저장소', 'import': '검토한 내보내기'}.get(r.get('scope'), r.get('scope'))) + '</span><span>' + esc(r.get('environment')) + '</span></div>' for r in report.get('roots', []))
    warnings = ''.join('<li>' + esc(k) + ' · ' + str(v) + '건</li>' for k, v in coverage.get('warnings', {}).items()) or '<li>명시한 한도 안에서 별도 읽기 경고 없음</li>'
    scan = coverage.get('session_scan', {})
    scan_text = '세션 파일 발견 ' + str(scan.get('files_found', 0)) + ' · 읽기 ' + str(scan.get('files_scanned', 0)) + ' · 포함 ' + str(scan.get('files_kept', 0)) + ' · 부분 읽기 ' + str(scan.get('partial_files', 0))
    scope_label = _map_scope(coverage)
    if coverage.get('session_scope') == 'project':
        scope_text = '지정한 업무 폴더 안의 작업 위치가 확인된 세션'
    elif scope_label:
        scope_text = scope_label + '가 기록 수집 대상입니다. 실제로 포함된 대화와 누락은 아래에서 확인하세요.'
    else:
        scope_text = '지정하거나 자동 발견한 저장소의 세션'
    filters = ' / '.join(_text(k) + ': ' + str(v) for kind in ('session_filter_reasons', 'session_skip_reasons') for k, v in coverage.get(kind, {}).items()) or '별도 제외 없음'
    activity = analysis.get('asset_activity', {})
    if knowledge is None:
        hero_lead = '전체 사용 기록은 크게 분류하고, 스킬·기억·지식으로 남기는 작업을 중심으로 자세히 살펴봅니다.'
        guide_title = '두 범위로 나눠 읽는 업무 보고서'
        guide_order = '전체 유형 → 저장 기록 모음 → 재사용할 문서'
        guide_first = ('<li><h3><span class="step-number" aria-hidden="true">1</span>전체 업무 유형</h3>'
                       '<a class="quick-link" href="#sessions">큰 분류 보기</a><p>자산을 저장하지 않은 세션도 업무 유형에 포함합니다. 저장된 절차가 있는 업무는 따로 표시합니다.</p></li>')
        knowledge_nav, knowledge_count, knowledge_section = '', '', ''
        deferred_intro = '개는 전체 유형 분류에만 포함했습니다. 실패·응답 미확인·여러 업무가 섞인 저장은 아래에 구분합니다.'
        footer = '로컬 생성 · 원본 수정 및 업로드 없음 · 추가 모델 호출 없음 · 재집계 자료: catalog.json'
    else:
        hero_lead = '실제 업무에 남은 지시, 실행 기록과 문서를 연결해 절차, 제약, 필요한 데이터, 산출물을 정리합니다.'
        guide_title = '업무 지식부터 확인하기'
        guide_order = '업무 지식 후보 → 관찰 기록 → 편집할 문서'
        guide_first = ('<li><h3><span class="step-number" aria-hidden="true">1</span>업무 지식 후보</h3>'
                       '<a class="quick-link" href="#knowledge">정리한 내용과 근거 보기</a><p>절차와 예외, 필요한 데이터와 최종 산출물을 읽고 연결된 기록을 확인합니다.</p></li>')
        knowledge_nav = '<a href="#knowledge">업무 지식 후보와 근거</a>'
        knowledge_count = '<li><strong>업무 지식 후보 ' + str(len(knowledge.get('workflows', []))) + '개</strong></li>'
        knowledge_section = _knowledge_html(knowledge, sessions) if knowledge.get('workflows') else ''
        deferred_intro = '개는 저장 기록 모음에서 제외했습니다. 추가 근거가 있는 업무는 업무 지식 후보에 표시합니다.'
        footer = '원본 기록을 근거로 만든 검토 자료 / 재집계 자료 catalog.json'
    if report.get('documents_only'):
        footer = '로컬에서 생성한 검토 자료입니다. 업무별 근거와 누락 범위를 확인하세요.'
    if knowledge is not None and not knowledge_section and 'account_map' not in report:
        knowledge_section = '<p id="knowledge" class="muted">연결한 업무 지식 후보가 없습니다.</p>'
    has_map = 'account_map' in report
    heading = '남겨 둔 업무 방식에서 재사용할 흐름 찾기'
    page = ['<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; font-src data:; base-uri \'none\'; form-action \'none\'"><title>', '내 업무 지도' if has_map else '업무와 지식', '</title><style>', font_css, CSS, MAP_CSS if has_map else '', FLOW_CSS, '</style></head><body><main>']
    if has_map:
        from work_decision_view import REVIEW_CSS
        page.insert(-1, REVIEW_CSS)
    if report.get('logic_only'):
        from work_rule_audit import decision_summary
        logic = report['account_map']['logic']
        checks = [c for group in logic for c in group['checks']]
        counts = {s:sum(c['state']==s for c in checks) for s in ('different','match','unknown')}
        page += ['<header class="hero"><h1>업무 기준 검토</h1>',
                 f'<p class="lead">{decision_summary(logic)}</p>',
                 '<ul class="overview-counts">',
                 f'<li><strong>불일치 {counts["different"]}개</strong></li>',
                 f'<li><strong>확인 필요 {counts["unknown"]}개</strong></li>',
                 f'<li><strong>일치 {counts["match"]}개</strong></li></ul></header>',
                 '<section class="report-section card account-map" id="account-map">',
                 *_logic_report(logic,web=True), _case_html(report['account_map']), '</section>',
                 '<a id="download-markdown" class="download" href="data:text/markdown;charset=utf-8;base64,',
                 markdown, '" download="업무자산.md">대조 결과 Markdown 받기</a>',
                 '<footer>', font_license, '</footer></main></body></html>']
        return ''.join(page)
    session_html = ''.join([
        '<section class="report-section card" id="sessions"><h2>전체 세션의 큰 업무 유형</h2><p class="section-lead">저장 여부와 관계없이 모든 세션을 분류합니다. 한 세션에 여러 유형이 있으면 중복 집계하며, 세션 수는 업무량이나 성과가 아닙니다.</p>',
        _table('전체 세션 업무 유형 표', ['업무 유형 후보', '전체 세션', '저장 기록 연결', '유형만 분류'], topic_rows or '<tr><td colspan="4">분류할 세션이 없습니다.</td></tr>'),
        '<details><summary>세션별 분류·출처 확인</summary>', _table('세션 관찰 표', ['세션 근거', '업무 유형 후보', '정리 범위', '출처'], session_rows or '<tr><td colspan="4">포함할 세션 근거가 없습니다.</td></tr>'), '</details></section>',
    ])
    saved_html = ''.join([
        ('<section class="report-section card" id="workflows"><h2>어떤 업무에서 무엇을 남겼나요?</h2><p class="section-lead">요청한 자료와 결과물, 저장 대상과 당시의 처리 순서를 보여 줍니다. 도구 응답만으로 파일이 지금도 남아 있는지 확인할 수는 없습니다.</p>' + flows + '</section>' if flows else
         '<p id="workflows" class="empty-state">이번 범위에서 업무와 연결된 저장 응답을 찾지 못했습니다.</p>'),
        '<section class="report-section card" id="domain-assets"><h2>지금 남아 있는 스킬과 메모</h2><p>분석한 폴더에서 찾은 스킬 설명과 업무 지식, 개인 선호입니다. 만든 대화를 찾지 못한 파일도 포함합니다.</p><p class="table-hint">표 안에서 가로·세로로 스크롤할 수 있습니다. 키보드로는 표를 선택한 뒤 방향키를 사용하세요.</p>',
        _table('스킬 지식 기억 출처 표', ['자산', '종류', '분류 후보', '출처'], rows or '<tr><td colspan="4">지정 범위에서 자산을 찾지 못했습니다.</td></tr>'), '</section>',
        '<section class="report-section card" id="deferred"><h2>저장 여부가 불분명한 기록</h2><p>업무 요청과 저장 응답을 연결하지 못한 기록입니다. 저장 근거가 없는 업무 묶음 ', str(ordinary_count), deferred_intro, '</p>',
        _table('보류한 업무 표', ['업무 대상', '보류 이유', '관찰 묶음', '출처'], deferred) if deferred else '<p class="muted">별도의 저장 실패·응답 미확인 묶음은 없습니다.</p>',
        '<p class="muted">자산 생성·수정 호출 ', str(activity.get('observed_changes', 0)), '개 중 업무 연결 미확인 ', str(activity.get('unlinked_changes', 0)), '개. 근거가 부족한 기록으로 상세 절차를 채우지 않습니다.</p><details><summary>일상 대화·단계 근거 부족 후보</summary><ul class="excluded-list">', excluded or '<li>별도 제외 후보 없음</li>', '</ul></details></section>',
    ])
    coverage_html = ''.join([
        '<section class="report-section card" id="coverage"><h2>수집 범위와 누락</h2><p>', scope_text, '</p><div class="roots">', roots, '</div><p>', esc(scan_text), '</p><p class="muted">', esc(filters), '</p><ul>', warnings, '</ul><div class="note">지정 폴더와 확인된 현재 사용자 세션 저장소만 관찰했습니다. 저장 근거가 없는 기록도 전체 유형 분류에 포함합니다. 공유 전 업무 이름·파일 이름·정의 설명을 검토하세요.</div></section>',
    ])
    if has_map:
        saved = ('<h3 id="saved-work">다시 쓰려고 저장한 업무 방식</h3>'
                 f'<p class="section-lead">{SAVE_GUIDE[0]}</p><p class="map-example">{SAVE_GUIDE[1]}</p>' + saved_html)
        scope = ('<h3 id="map-scope">어떤 기록을 분석했나요?</h3>'
                 '<p>분석한 대화와 읽지 못한 범위를 먼저 확인하고 세션별 출처를 추적할 수 있습니다.</p>'
                 + coverage_html + session_html)
        panels, active_css = _account_html(report['account_map'], sessions, knowledge_section, saved, scope, scope_label)
        page.insert(-1, PANEL_CSS + active_css)
        page += ['<div class="account-map map-shell" id="account-map">',
                 '<header class="map-head"><h1>내 업무 지도</h1>',
                 '<a id="download-markdown" class="download" href="data:text/markdown;charset=utf-8;base64,',
                 markdown, '" download="업무자산.md">Markdown 저장 ↓</a></header>', panels, '</div>']
    else:
        page += ['<header class="hero"><div class="hero-brand"><span class="brand-mark" aria-hidden="true">W</span>'
                 '<span class="eyebrow">WORK CONTEXT</span></div><h1>', heading, '</h1><p class="lead">', hero_lead, '</p></header>',
            '<section class="quick-start" id="report-start" aria-label="집계 결과"><ul class="overview-counts" aria-label="이번 보고서에서 확인한 범위">', knowledge_count, '<li><strong>전체 세션 ', str(len(sessions)), '개</strong></li><li><strong>저장 기록이 있는 업무 ', str(len(analysis.get('workflows', []))), '개</strong></li><li><strong>자산 정의 ', str(counts.get('defined_assets', 0)), '개</strong></li></ul><a id="download-markdown" class="download" href="data:text/markdown;charset=utf-8;base64,', markdown, '" download="업무자산.md">업무 자산 Markdown 받기</a><details><summary>보고서 읽는 방법</summary><div class="quick-heading"><h2>', guide_title, '</h2><p>', guide_order, '</p></div><ol class="quick-steps">',
            guide_first,
            '<li><h3><span class="step-number" aria-hidden="true">2</span>저장 기록이 있는 업무</h3><a class="quick-link" href="#workflows">상세 흐름 보기</a><p>스킬·기억·지식 생성·수정 호출의 응답이 관찰된 업무를 골랐습니다. 하려던 일과 실제 도구 동작도 함께 봅니다.</p><small>스킬 불러오기만으로 선정하지 않습니다.</small></li>',
            '<li><h3><span class="step-number" aria-hidden="true">3</span>팀의 업무 지식으로 정리</h3><p>다운로드한 문서에서 기준과 예외를 보완하세요.</p></li></ol></details></section>',
            '<details class="guide-nav"><summary>필요한 내용 바로 찾기</summary><nav aria-label="보고서 목차">', knowledge_nav, '<a href="#sessions">전체 세션의 큰 분류</a><a href="#workflows">저장 기록이 있는 업무</a><a href="#domain-assets">발견한 스킬·지식·기억</a><a href="#deferred">저장·연결 미확인</a><a href="#coverage">수집 범위</a></nav></details>',
                knowledge_section, session_html, saved_html, coverage_html]
    page += ['<footer>', footer, '<br>기록의 정의·저장 응답·실제 성공은 서로 다릅니다. 실행 가능한 스킬이나 공식 규정으로 자동 등록하지 않습니다.', font_license, '</footer></main></body></html>']
    return ''.join(page)
