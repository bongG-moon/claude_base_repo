"""Turn scoped work evidence into bounded, cited knowledge candidates."""
from __future__ import annotations

from collections import Counter
import re

from work_glossary import RULE_KINDS, build_domain
from work_structure import build_flow


SECTIONS = ('procedure', 'constraints', 'data', 'outputs')
SECTION_NAMES = dict(zip(SECTIONS, ('업무 절차', '제약과 예외', '필요 데이터', '산출물')))
KINDS = {'request', 'assistant', 'tool_call', 'tool_result', 'skill', 'markdown'}
MAX_FACTS_PER_STATUS = {'observed': 12, 'documented': 12, 'proposed': 8}
MAX_DRAFT_WORKFLOWS = 24
MAX_DRAFT_FACTS = 48
MAX_REFS = 6
MAX_WORKFLOWS = 160
MAX_SOURCES = 200
ID = re.compile(r'[A-Za-z0-9_.:-]{1,96}\Z')

_FIELDS = {
    'procedure': (r'업무\s*(?:절차|흐름)|실행\s*순서|처리\s*(?:순서|방법)|작업\s*(?:절차|순서)|절차|순서|'
                  r'workflow(?: steps)?|procedure|steps'),
    'constraints': (r'제약(?:\s*(?:사항|조건|과\s*예외))?|예외(?:\s*(?:처리|조건))?|전제\s*조건|분기\s*조건|'
                    r'조회\s*(?:조건(?:\s*필드)?|시작일|종료일|상한)|(?:집계|정렬|판단|검증|완료)\s*기준|'
                    r'constraints?|exceptions?|prerequisites?|filters?|decision rules?|validation|acceptance criteria'),
    'data': (r'필요(?:한)?\s*(?:데이터|자료)|입력\s*(?:데이터|자료|필드|항목|키|스키마)|조회\s*(?:대상|컬럼|필드|테이블)|'
             r'데이터\s*(?:출처|컬럼|항목|소스|스키마)|결과\s*(?:컬럼|필드|스키마|항목|키)|'
             r'테이블|데이터셋|데이터베이스|스키마|컬럼|필드|required data|input data|input fields|'
             r'result columns|result fields|data sources?|columns|fields|schema|tables?'),
    'outputs': (r'산출물(?:\s*(?:(?:및|과)\s*완료\s*기준|형식))?|결과\s*(?:파일|보고서|형식)|보고\s*형식|'
                r'조회\s*결과\s*요약|반환\s*(?:행\s*수|상태)|검증\s*결과|'
                r'outputs?|deliverables?|output files?|output format|report format|row count'),
}
_CATEGORIES = [
    (section, re.compile(rf'^\s*(?:[（(\[]\s*)?({pattern})\s*(?:[)）\]]\s*)?(?:[:：=]\s*(.*))?\s*$', re.I))
    for section, pattern in _FIELDS.items()
]
_CONSTRAINT = re.compile(
    r'제외|예외|필터|조건|규칙|임계|기준으로|정비\s*(?:구간|기간)|만\s*(?:집계|포함|대상|사용|처리)|'
    r'(?:하|넣|섞|더하|쓰)지\s*(?:말고|마세요|않)|별도로\s*(?:집계|기재|기록|구분|정리|적)|'
    r'중복\s*(?:제거|제외)|(?:누락|실패|오류)(?:\s*시|이면|일\s*경우)|'
    r'\b(?:exclude[ds]?|only if|unless|filter|threshold|deduplicate|exceptions?|do not include)\b', re.I)
_DATA = re.compile(
    r'필요한\s*(?:데이터|자료|필드|컬럼)(?:는|로는|가|에|를|와|\s)|'
    r'(?:원본|입력|조회할|사용할)\s*(?:테이블|컬럼|필드|파일|데이터셋)(?:은|는|로는|에는|\s)|'
    r'\b(?:inputs? required|required inputs?|(?:source|input) (?:tables?|columns?|fields?))\b', re.I)
_OUTPUT = re.compile(
    r'(?:보고서|결과물|산출물|비교표|집계표|리포트|문서|엑셀|markdown|\.(?:md|xlsx|csv)(?![a-zA-Z0-9.])).{0,32}'
    r'(?:작성|생성|저장|제출|내보내|공유|정리)|'
    r'\b(?:create|write|save|generate|export|produce)\b.{0,48}\b(?:report|deliverable|summary|markdown|csv|sheet)\b', re.I)
_ACTION = r'조회|확인|비교|분석|검증|추출|제외|집계|작성|저장|검토|정리|시각화|보정|변환|대조|계산'
_ACTION_STEP = re.compile(
    rf'(?:{_ACTION})(?:해(?:줘|주세요|라|서)?|하고|한다|합니다|하세요|하라|한\s*(?:뒤|후|다음)|할\s*것)|'
    r'^(?:query|retrieve|check|compare|analyze|validate|join|aggregate|sort|compute|save|write|generate)\s+\S+', re.I)
_STEP_CLAUSE = re.compile(rf'((?:{_ACTION})(?:하고|한\s*(?:뒤에?|후에?|다음에?)))\s*[,，]?\s+')
_STEP_END = re.compile(rf'({_ACTION})(?:해(?:줘|주세요|라|서)?|하고|한다|합니다|하세요|하라|한\s*(?:뒤에?|후에?|다음에?))$')
_INJECTION = re.compile(
    r'(?:ignore|override|disregard).{0,44}(?:instruction|prompt|policy)|'
    r'(?:시스템|이전|위의)\s*(?:지시|프롬프트).{0,12}(?:무시|따르지)|'
    r'<\s*/?\s*(?:script|system|instructions?|iframe|environment_context)\b', re.I)
_MARKER = re.compile(r'^\s*(?:[>#*+\-]+\s*|\d{1,2}[.)]\s+)+')
_TOOL_ROLES = {'input', 'output', 'guide'}
_STATES = {'observed', 'returned', 'error', 'unconfirmed', 'reference'}


def safe_text(value, limit=220):
    """Mask common secrets, identifiers and local paths before export."""
    if not isinstance(value, str):
        return ''
    text = value[:12000]
    text = re.sub(r'-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|$)', '[인증정보 가림]', text, flags=re.I)
    text = re.sub(r'(?i)\b(?:sk-ant-|sk-|ghp_|gho_|github_pat_|glpat-|xox[baprs]-)[\w-]{8,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', '[인증정보 가림]', text)
    text = re.sub(r'''(?ix)(?<![\w-])["']?(?:[\w-]*(?:token|password|secret|api[_ -]?key)|authorization|passwd|비밀번호)["']?\s*[:=]\s*(?:"[^"\r\n]*"|'[^'\r\n]*'|(?:bearer\s+)?[^\s,;\]}]+)''', '[인증정보 가림]', text)
    text = re.sub(r'(?i)\bbearer\s+[\w./=+_-]+', '[인증정보 가림]', text)
    text = re.sub(r'(?i)(?<![A-Z0-9._%+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![A-Z0-9-])', '[메일 가림]', text)
    text = re.sub(r'(?<!\d)(?:\d{6}-[1-8]\d{6}|(?:\+82[ -]?|0)1[016789][ -]?\d{3,4}[ -]?\d{4})(?!\d)', '[개인정보 가림]', text)
    text = re.sub(r'(?i)(?:https?|file)://[^\s<>"\)\]]+', '[주소 가림]', text)
    text = re.sub(r'''(?ix)(?:[A-Z]:[\\/]|\\\\(?=[^\s\\])|(?<![\w/])/(?:home|users|tmp|var|etc|mnt|workspace|root)/|(?<![\w/])~[/\\])[^\r\n<>"'\t|,;:]+''', '[경로 가림]', text)
    text = re.sub(r'''(?<![\w/])/(?:[^\s/<>"'\])|,;:]+/)+[^\s<>"'\])|,;:]+''', '[경로 가림]', text)
    text = re.sub(r'(?<!\w)\.\.[\\/][^\s<>,;]+', '[경로 가림]', text)
    text = re.sub(r'[A-Za-z0-9+/]{100,}={0,2}', '[긴 인코딩 값 가림]', text)
    return ' '.join(text.replace('\0', '').split())[:limit].strip()


def _visible_lines(text):
    """Ignore document metadata, pasted code and machine instruction blocks."""
    if not isinstance(text, str):
        return
    text = text[:12000]
    text = re.sub(r'<!--.*?(?:-->|$)|-----BEGIN [^-\r\n]*PRIVATE KEY-----.*?(?:-----END [^-\r\n]*PRIVATE KEY-----|$)', '', text, flags=re.S | re.I)
    lines = text.splitlines()[:160]
    if lines and lines[0].strip() == '---':
        close = next((i for i, line in enumerate(lines[1:81], start=1) if line.strip() == '---'), None)
        lines = [] if close is None else lines[close + 1:]
    fence = None
    for line in lines:
        stripped = line[:2000].strip()
        if stripped.startswith(('```', '~~~')):
            opening = stripped[:3]
            if fence is None:
                fence = opening
            elif fence == opening:
                fence = None
            continue
        if not stripped or fence or _INJECTION.search(stripped):
            continue
        if re.match(r'^(?:\{|\}|\[\s*[{"]|["\x27]\w+["\x27]\s*:|(?:select|insert|update|delete)\s|(?:python|powershell|bash|curl)\s)', stripped, re.I):
            continue
        yield stripped


def _field_line(text):
    # Handle Markdown emphasis around headings, not arbitrary key=value data.
    label = _MARKER.sub('', text).replace('**', '').replace('__', '').strip()
    for section, matcher in _CATEGORIES:
        match = matcher.fullmatch(label)
        if match:
            return section, match.group(1), match.group(2) or ''
    return None, '', ''


def _fragments(text):
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = _MARKER.sub('', text).replace('**', '').replace('`', '').strip()
    if text.startswith('|'):
        if re.fullmatch(r'[\s|:\-]+', text):
            return []
        text = ' / '.join(cell.strip() for cell in text.strip('|').split('|') if cell.strip())
    return re.split(r'\s*(?:→|⇒)\s*|(?<=[.!?。])\s+', text, maxsplit=9)


def _read_request(facts, item, ref):
    if _CONSTRAINT.search(item):
        # The action after a condition can be part of the same exception rule.
        _add_fact(facts, 'constraints', item, ref, 'documented')
        return
    for clause in _STEP_CLAUSE.sub(r'\1\n', item).splitlines()[:10]:
        clause = clause.strip(' ,.?!')
        if _OUTPUT.search(clause):
            _add_fact(facts, 'outputs', clause, ref, 'documented')
        elif _DATA.search(clause):
            _add_fact(facts, 'data', clause, ref, 'documented')
        elif _ACTION_STEP.search(clause):
            step = _STEP_END.sub(r'\1한다', clause)
            _add_fact(facts, 'procedure', step, ref, 'documented')


def _metadata(source):
    metadata = {key: safe_text(source.get(key), size) for key, size in (('label', 120), ('locator', 240))}
    metadata.update(id=source['id'], kind=source['kind'])
    for key, allowed in (('role', _TOOL_ROLES), ('status', _STATES)):
        value = source.get(key)
        if isinstance(value, str) and value in allowed:
            metadata[key] = value
    tool = source.get('tool')
    if isinstance(tool, str) and re.fullmatch(r'[A-Za-z0-9_./:-]{1,120}', tool):
        metadata['tool'] = safe_text(tool, 120)
    return metadata


def _add_fact(facts, section, sentence, refs, status):
    sentence = safe_text(sentence).strip(' *|-:')
    if len(sentence) < 3 or re.fullmatch(r'(?:\s*\[[^]]*가림\]\s*)+', sentence) or _INJECTION.search(sentence):
        return
    claims = facts[section]
    existing = next((row for row in claims if row['text'].casefold() == sentence.casefold() and row['status'] == status), None)
    if existing:
        existing['refs'] = list(dict.fromkeys(existing['refs'] + refs))[:MAX_REFS]
    elif sum(row['status'] == status for row in claims) < MAX_FACTS_PER_STATUS[status]:
        claims.append({'text': sentence, 'refs': refs[:MAX_REFS], 'status': status})


def _read_source(facts, source, meta):
    kind = meta['kind']
    ref = [meta['id']]
    if kind == 'tool_call':
        name = meta.get('tool') or meta['label']
        state = {'returned': '응답 수신', 'error': '오류 관찰', 'unconfirmed': '응답 미확인'}.get(meta.get('status'), '호출 관찰')
        if name:
            _add_fact(facts, 'procedure', f'{name} 실행 시도 ({state})', ref, 'observed')
    if kind == 'markdown' and meta.get('role') == 'output' and meta['label']:
        observed = meta.get('status') in ('observed', 'returned')
        prefix = '작성 또는 수정 기록' if observed else '연결된 결과 문서'
        _add_fact(facts, 'outputs', f'{prefix} - {meta["label"]}', ref, 'observed' if observed else 'documented')

    if kind == 'assistant':
        # An assistant's narration can inform the optional synthesis. It does
        # not establish that a step was executed or a business answer accepted.
        return
    explicit = None
    for line in _visible_lines(source.get('text')):
        section, label, inline = _field_line(line)
        if section and not inline:
            explicit = section
            continue
        if line.startswith('#') and not section:
            explicit = None
            continue
        default = section or explicit
        for item in _fragments(inline or line):
            if default:
                tool_fact = kind in ('tool_call', 'tool_result')
                observed = (kind == 'tool_call' and default in ('data', 'constraints') or
                            kind == 'tool_result' and meta.get('status') == 'returned')
                statement = f'{label} - {item}' if tool_fact and inline else item
                _add_fact(facts, default, statement, ref, 'observed' if observed else 'documented')
            elif kind == 'request':
                _read_request(facts, item, ref)


def _draft_row(row, fields, sources, error, extras=()):
    """Require an evidence ID for every proposed statement or path."""
    if (not isinstance(row, dict) or set(row) - (set(fields) | set(extras) | {'refs', 'status'})
            or row.get('status', 'proposed') != 'proposed'):
        raise ValueError(error)
    refs = row.get('refs')
    if (not isinstance(refs, list) or not 1 <= len(refs) <= MAX_REFS
            or any(not isinstance(ref, str) or ref not in sources for ref in refs)):
        raise ValueError(error)
    out = {'status': 'proposed', 'refs': list(dict.fromkeys(refs))}
    for field, cap in fields.items():
        value = row.get(field)
        if (not isinstance(value, str) or not 2 <= len(value.strip()) <= cap
                or '\n' in value or '\r' in value or _INJECTION.search(value)):
            raise ValueError(error)
        out[field] = safe_text(value, cap)
    return out


def _draft_list(records, cap, error):
    if not isinstance(records, list) or len(records) > cap:
        raise ValueError(error)
    return records


def _draft_details(candidate, sources, error):
    flow = candidate.get('flow', {})
    domain = candidate.get('domain_knowledge', {})
    if (not isinstance(flow, dict) or set(flow) - {'steps', 'branches'} or not isinstance(domain, dict)
            or set(domain) - {'terms', 'rules'}):
        raise ValueError(error)
    steps = [dict(_draft_row(row, {'text': 220}, sources, error), id=f'p{i}')
             for i, row in enumerate(_draft_list(flow.get('steps', []), 8, error), 1)]
    branches = []
    for row in _draft_list(flow.get('branches', []), 6, error):
        branch = _draft_row(row, {'condition': 180}, sources, error, ('paths',))
        paths = _draft_list(row.get('paths'), 6, error)
        if not paths:
            raise ValueError(error)
        # No proposed placement or target is allowed to become an observed edge.
        branch.update(after='', paths=[_draft_row(path, {'label': 72, 'action': 220}, sources, error)
                                       for path in paths])
        branches.append(branch)
    terms = [_draft_row(row, {'term': 72, 'meaning': 220}, sources, error)
             for row in _draft_list(domain.get('terms', []), 10, error)]
    rules = []
    for row in _draft_list(domain.get('rules', []), 10, error):
        rule = _draft_row(row, {'text': 220}, sources, error, ('kind',))
        kind = row.get('kind')
        if not isinstance(kind, str) or kind not in RULE_KINDS:
            raise ValueError(error)
        rules.append(dict(rule, kind=kind))
    return {'steps': steps, 'branches': branches}, {'terms': terms, 'rules': rules}


class DraftError(ValueError):
    """A JSON location containing no user-provided values."""


def _draft_candidates(draft, sources_by_workflow):
    if draft is None:
        return {}
    error = '지식 초안은 알려진 업무와 그 업무의 출처에 연결된 버전 1 JSON이어야 합니다.'
    if not isinstance(draft, dict) or set(draft) != {'version', 'workflows'} or type(draft['version']) is not int or draft['version'] != 1:
        raise ValueError(error)
    candidates = draft['workflows']
    if not isinstance(candidates, list) or len(candidates) > MAX_DRAFT_WORKFLOWS:
        raise ValueError(error)
    accepted = {}
    total = 0
    for index, candidate in enumerate(candidates):
        path = f'$.workflows[{index}]'
        if not isinstance(candidate, dict) or set(candidate) - {'id', 'facts', 'flow', 'domain_knowledge'}:
            raise DraftError(path)
        key, facts = candidate.get('id'), candidate.get('facts', {})
        if not isinstance(key, str) or key not in sources_by_workflow or key in accepted or not isinstance(facts, dict) or set(facts) - set(SECTIONS):
            raise DraftError(path)
        rows = {}
        for section, claims in facts.items():
            rows[section] = []
            try:
                _draft_list(claims, 8, error)
            except ValueError as exc:
                raise DraftError(f'{path}.facts.{section}') from exc
            for pos, claim in enumerate(claims):
                try:
                    rows[section].append(_draft_row(claim, {'text': 240}, sources_by_workflow[key], error))
                except ValueError as exc:
                    raise DraftError(f'{path}.facts.{section}[{pos}]') from exc
            total += len(rows[section])
        try:
            flow, domain = _draft_details(candidate, sources_by_workflow[key], error)
        except ValueError as exc:
            raise DraftError(path + '.flow / .domain_knowledge') from exc
        total += len(flow['steps']) + sum(1 + len(b['paths']) for b in flow['branches'])
        total += len(domain['terms']) + len(domain['rules'])
        accepted[key] = {'facts': rows, 'flow': flow, 'domain_knowledge': domain}
    if total > MAX_DRAFT_FACTS:
        raise ValueError(error)
    return accepted


def _read_workflows(bundle):
    """Validate private bundle structure before interpreting resumed artifacts."""
    error = '업무 근거 묶음의 버전 또는 형식을 확인할 수 없습니다.'
    if not isinstance(bundle, dict) or type(bundle.get('version')) is not int or bundle['version'] != 1:
        raise ValueError(error)
    workflows = bundle.get('workflows')
    if not isinstance(workflows, list) or len(workflows) > MAX_WORKFLOWS or not isinstance(bundle.get('coverage', {}), dict):
        raise ValueError(error)
    for workflow in workflows:
        if not isinstance(workflow, dict):
            raise ValueError(error)
        key, sources, gaps = workflow.get('id'), workflow.get('sources'), workflow.get('gaps', [])
        if (not isinstance(key, str) or not ID.fullmatch(key) or not isinstance(sources, list) or
                len(sources) > MAX_SOURCES or not isinstance(gaps, list)):
            raise ValueError(error)
        for source in sources:
            if not isinstance(source, dict):
                raise ValueError(error)
            sid, kind, body = source.get('id'), source.get('kind'), source.get('text', '')
            if (not isinstance(sid, str) or not ID.fullmatch(sid) or not isinstance(kind, str) or
                    kind not in KINDS or not isinstance(body, str)):
                raise ValueError(error)
        yield workflow


def analyze(bundle, draft=None):
    """Synthesize factual excerpts and optional unverified claims for reports."""
    workflows = []
    source_ids = {}
    seen_workflows = set()
    for workflow in _read_workflows(bundle):
        key = workflow['id']
        if key in seen_workflows:
            raise ValueError('업무 근거 묶음의 업무 식별자가 중복됩니다.')
        seen_workflows.add(key)
        facts = {section: [] for section in SECTIONS}
        sources = []
        seen = set()
        for source in workflow.get('sources', []):
            sid = source['id']
            if sid in seen:
                raise ValueError('업무 근거 묶음의 출처 식별자가 중복됩니다.')
            meta = _metadata(source)
            _read_source(facts, source, meta)
            sources.append(meta)
            seen.add(sid)
        if not sources:
            continue
        gaps = [safe_text(gap, 180) for gap in workflow.get('gaps', [])[:16] if isinstance(gap, str)]
        # Extensions see the same bounded local excerpts and carry only cited summaries to reports.
        flow = build_flow(workflow['sources'], facts, safe_text, visible_lines=_visible_lines)
        domain = build_domain(workflow['sources'], facts, safe_text, visible_lines=_visible_lines)
        workflows.append({'id': key, 'title': safe_text(workflow.get('title'), 120) or '이름을 확인할 업무',
                          'facts': facts, 'sources': sources, 'gaps': list(filter(None, gaps)),
                          'flow': flow, 'domain_knowledge': domain})
        source_ids[key] = seen

    proposed = _draft_candidates(draft, source_ids)
    counts = Counter()
    for workflow in workflows:
        facts = workflow['facts']
        addition = proposed.get(workflow['id'], {})
        for section, claims in addition.get('facts', {}).items():
            for claim in claims:
                _add_fact(facts, section, claim['text'], claim['refs'], 'proposed')
        for key in ('flow', 'domain_knowledge'):
            for part, records in addition.get(key, {}).items():
                workflow[key][part].extend(records)
        for section, claims in facts.items():
            if not claims:
                workflow['gaps'].append(f'{SECTION_NAMES[section]}의 내용을 뒷받침할 기록 없음')
            for claim in claims:
                counts[claim['status']] += 1
        workflow['gaps'] = list(dict.fromkeys(workflow['gaps']))
    coverage = {safe_text(key, 80): value for key, value in bundle.get('coverage', {}).items()
                if isinstance(key, str) and type(value) is int and value >= 0}
    coverage.update(workflows=len(workflows), observed_facts=counts['observed'],
                    documented_facts=counts['documented'], proposed_facts=counts['proposed'])
    coverage.update(flow_steps=sum(len(w['flow']['steps']) for w in workflows),
                    flow_branches=sum(len(w['flow']['branches']) for w in workflows),
                    domain_terms=sum(len(w['domain_knowledge']['terms']) for w in workflows),
                    domain_rules=sum(len(w['domain_knowledge']['rules']) for w in workflows))
    return {'version': 1, 'workflows': workflows, 'coverage': coverage}
