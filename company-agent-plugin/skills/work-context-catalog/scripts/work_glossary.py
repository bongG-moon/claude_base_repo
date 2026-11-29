"""Extract task-specific definitions and work rules with explicit provenance."""
from __future__ import annotations

from collections import Counter
import re


MAX_TERMS = 20
MAX_RULES = 20
MAX_REFS = 6
RULE_KINDS = ('decision', 'validation', 'exception', 'method', 'data')
_DOCUMENT_KINDS = {'request', 'markdown', 'skill'}
_GLOSSARY = re.compile(
    r'(?:(?:업무|현장|사내|도메인|데이터)\s*)?(?:용어(?:\s*(?:와\s*정의|정리|정의|설명|집|사전))?|'
    r'약어(?:\s*(?:정의|집))?|데이터\s*사전|(?:업무\s*)?필드\s*(?:정의|설명)|'
    r'(?:domain |business )?(?:glossary|terminology|definitions)|data dictionary)', re.I)
_TERM_HEADERS = {'용어', '업무용어', '현장용어', '약어', '컬럼', '컬럼명', '필드', '필드명',
                 '코드명', 'term', 'businessterm', 'acronym', 'column', 'columnname', 'field', 'fieldname'}
_MEANING_HEADERS = {'정의', '뜻', '의미', '설명', '업무정의', '업무의미', 'definition', 'meaning', 'description'}
_CONDITION_HEADERS = {'조건', '분기조건', '적용조건', '예외조건', '판단조건', '판단기준', '상황', 'condition', 'case', 'when'}
_ACTION_HEADERS = {'조치', '행동', '처리', '방법', '대응', '처리방법', '대응방법', '후속조치', 'action', 'handling', 'then'}
_NOT_TERMS = {'업무', '내용', '설명', '조건', '기준', '절차', '정의', '요약', '비고', '예시', '참고', 'name', 'status',
              'example', 'note', 'condition', 'action', 'steps', 'rule', 'meaning', 'code'}
_SECRET = re.compile(r'(?i)(?:password|passwd|credential|secret|private[_ -]?key|access[_ -]?token|api[_ -]?key|authorization|\btoken\b|비밀번호|인증정보)')
_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*$')
_ITEM = re.compile(r'^\s*(?:[-*+>]\s+|\d{1,2}[.)]\s+)')
_TERM_TEXT = re.compile(r'[가-힣A-Za-z][가-힣A-Za-z0-9_ .%&/()\-]{0,47}\Z')
_FIELD_NAMES = re.compile(r'^(?:필요 데이터|결과 컬럼|결과 필드|입력 필드|컬럼|필드|(?:result |input )?(?:columns|fields))\s*[:：]\s*(.+)$', re.I)
_RULE_LABEL = (
    ('validation', re.compile(r'(?:검증|완료|품질|승인|합격)\s*(?:조건|기준)|validation(?: rules?| criteria)?|acceptance criteria|quality gates?', re.I)),
    ('exception', re.compile(r'(?:제약\s*(?:사항|조건|과\s*예외)|예외(?:\s*(?:처리|조건|대응))?|제외\s*(?:조건|기준)|exceptions?|constraints?)', re.I)),
    ('decision', re.compile(r'(?:(?:업무|집계|판단|선정|산정|적용|발행|분류|구분)\s*(?:기준|규칙)|업무\s*지식|의사\s*결정\s*기준|business rules?|decision rules?|work knowledge)', re.I)),
    ('data', re.compile(r'(?:데이터|입력값|원천값|컬럼)\s*(?:해석|산정|보정|매핑|변환)(?:\s*(?:기준|규칙))?|data rules?|data semantics', re.I)),
    ('method', re.compile(r'(?:업무\s*(?:노하우|요령|수행\s*요령)|실무\s*(?:노하우|요령)|work(?:flow)? tips|operating practices?)', re.I)),
)
_MISSING_DATA_ACTION = (r'(?:제외|보류|격리)(?!\s*(?:건|목록|리포트|문서|파일|표(?:\s|$)|된|사례))|'
                        r'검토\s*목록(?:에|으로)?\s*(?:별도로\s*)?(?:남기|남겨|남긴|기록|추가|등록|보내|올리|이관|적어|관리)|'
                        r'별도\s*(?:표시|집계|정리)')
_SEMANTIC_RULE = (
    ('validation', re.compile(r'(?:원본|기준값|합계|수량|합계값|재고|금액).{0,35}(?:일치|불일치).{0,45}(?:때만|경우|확인|대조|검증|제출|보류|완료|재검토)|(?:오차|편차|정확도|누락률).{0,35}(?:이내|미만|이상|이하|초과).{0,35}(?:허용|충족|합격|통과|재검토|확인)|\b(?:validate|verify|reconcile)\b.{1,65}\b(?:matches?|totals?|within|threshold|against)\b', re.I)),
    ('exception', re.compile(r'(?:합산|반영|제출|집계|포함|변경|입력|확정|발행)하지\s*(?:말고|않|마)|'
                             r'(?:집계|계산|총합|보고|승인).{0,25}에서.{0,18}제외|'
                             rf'(?:누락|빈칸|공란|중복|실패|빈\s*행|없으면|비면|정비\s*(?:기간|구간)).{{0,38}}(?:{_MISSING_DATA_ACTION})|'
                             r'\b(?:exclude|skip|omit)\b.{1,50}\b(?:missing|blank|null|duplicate|cancelled|maintenance)\b|'
                             r'\bdo not (?:include|count|aggregate|submit)\b', re.I)),
    ('decision', re.compile(r'(?:경우|일\s*때|이면|라면|때만|이면만|이라면).{0,60}(?:포함|계산|집계|분류|대조|확정|승인|보정|전환|별도\s*(?:처리|표시))|(?:기준|임계값)(?:으로|에\s*따라).{0,45}(?:산정|계산|분류|판단|보정|변환|확정)|(?:만\s*(?:합계|집계|계산|포함|확정|반영))|\b(?:only if|unless)\b.{1,65}\b(?:include|count|post|approve|classify|mark|process)\b|\bif\b.{1,60}\b(?:then|classify|count|include|flag|approve|reconcile)\b', re.I)),
    ('data', re.compile(r'(?:필드|컬럼|필드명|컬럼명|키값|기준일|일자|생산일).{0,35}(?:재계산|보정|환산|변환|정규화|매핑)|\b(?:map|normalize|derive|convert)\b.{1,42}\b(?:field|column|key|date|unit)\b', re.I)),
)
_SOURCE_RULE = re.compile(r'^(?:제약 조건|예외 조건)\s*[:：]\s*(.+)$')


def _plain(value):
    value = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', value)
    value = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', value)
    return _ITEM.sub('', value).replace('**', '').replace('`', '').strip()


def _key(value):
    return re.sub(r'\s+', '', value.casefold())


def _meaning_key(value):
    return re.sub(r'\s+', ' ', value.casefold().rstrip(' .!?。'))


def _rule_label(value):
    return next((kind for kind, pattern in _RULE_LABEL if pattern.fullmatch(value.strip())), None)


def _semantic_rule(value):
    return next((kind for kind, pattern in _SEMANTIC_RULE if pattern.search(value)), None)


def _in_context(value, section):
    if section in ('validation', 'exception', 'method', 'data'):
        return section
    return _semantic_rule(value) or (section if section in RULE_KINDS else None)


def _term_pair(value, glossary):
    korean = re.fullmatch(r'(.{1,48}?)\s*(이란|란|은|는)\s+(.{3,380})', value)
    if korean:
        term, marker, meaning = korean.groups()
        if marker in ('이란', '란') or re.search(r'(?:의미|뜻|정의)\s*(?:한|합)다|(?:의미|뜻)\s*합니다|(?:말한다|가리킨다|가리킵니다)[.!?。]?$', meaning):
            return term, meaning
    named = re.fullmatch(r'(.{3,160}?)[을를]\s+(["\'“‘]?[^"\'“”‘’]+["\'”’]?)\s*(?:이)?라고\s*(?:정의한다|정의합니다|부른다|부릅니다|한다|합니다|말한다)[.!?。]?', value)
    if named:
        return named[2], named[1]
    english = re.fullmatch(r'(.{1,48}?)\s+(?:means|refers to|stands for|is defined as)\s+(.{3,380})', value, re.I)
    if english:
        return english[1], english[2]
    label = re.fullmatch(r'(.{1,48}?)\s*[:：=]\s*(.{3,380})', value)
    if not label:
        return None
    term, meaning = (part.strip() for part in label.groups())
    explicit = re.fullmatch(r'(?:업무\s*)?(?:용어|약어|정의)\s+(.+)|(.+?)\s*(?:의\s*)?(?:정의|뜻|의미)', term)
    if explicit:
        return (explicit[1] or explicit[2]), meaning
    looks_formal = re.fullmatch(r'[A-Z][A-Z0-9.-]{1,11}|[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]{1,35}', term)
    if glossary or (looks_formal and (re.search(r'[가-힣]{2}', meaning) or len(meaning.split()) >= 3)):
        return term, meaning
    return None


def _table_kind(cells, glossary):
    keys = [_key(cell) for cell in cells]
    meaning = next((i for i, key in enumerate(keys) if key in _MEANING_HEADERS), None)
    term = next((i for i, key in enumerate(keys) if key in _TERM_HEADERS or (glossary and key in ('항목', '이름', 'name'))), None)
    if term is not None and meaning is not None:
        return 'term', term, meaning
    condition = next((i for i, key in enumerate(keys) if key in _CONDITION_HEADERS), None)
    action = next((i for i, key in enumerate(keys) if key in _ACTION_HEADERS), None)
    return ('rule', condition, action) if condition is not None and action is not None else None


def _add_term(rows, term, meaning, refs, status, safe_text):
    term = safe_text(term.strip(' "\'“”‘’'), 80)
    meaning = safe_text(meaning, 200).strip(' *|-:')
    if (not _TERM_TEXT.fullmatch(term) or _key(term) in _NOT_TERMS or _GLOSSARY.fullmatch(term) or
            _rule_label(term) or _SECRET.search(term) or (meaning and _key(term) == _key(meaning))):
        return
    if meaning and (len(meaning) < 3 or re.fullmatch(r'(?:\s*\[[^]]*가림\]\s*)+', meaning)):
        return
    key = (_key(term), _meaning_key(meaning), status)
    if key not in rows:
        rows[key] = {'term': term, 'meaning': meaning, 'refs': [], 'status': status}
    rows[key]['refs'] = list(dict.fromkeys(rows[key]['refs'] + refs))[:MAX_REFS]


def _add_rule(rows, kind, text, refs, status, safe_text):
    text = safe_text(text, 220).strip(' *|-:')
    if (not kind or len(text) < 6 or re.fullmatch(r'(?:\s*\[[^]]*가림\]\s*)+', text) or
            re.match(r'(?i)^(?:조회 (?:상한|조건 필드)|MCP 입력 이름|반환 (?:행 수|상태))\s*[-:]', text)):
        return
    key = (kind, _meaning_key(text), status)
    if key not in rows:
        rows[key] = {'text': text, 'refs': [], 'status': status, 'kind': kind}
    rows[key]['refs'] = list(dict.fromkeys(rows[key]['refs'] + refs))[:MAX_REFS]


def _document(source, terms, rules, safe_text, visible_lines):
    ref = [source['id']]
    section, level, table, pending = None, 0, None, None
    for raw in visible_lines(source.get('text')):
        heading = _HEADING.fullmatch(raw)
        if heading:
            title = _plain(heading[2])
            table, pending = None, None
            depth = len(heading[1])
            if _GLOSSARY.fullmatch(title):
                section, level = 'glossary', depth
            elif kind := _rule_label(title):
                section, level = kind, depth
            elif section == 'glossary' and depth > level:
                pending = title
            elif depth <= level or section == 'glossary':
                section, level = None, 0
            continue
        line = _plain(raw)
        if line.startswith('|'):
            cells = [cell.replace(r'\|', '|').strip() for cell in re.split(r'(?<!\\)\|', line.strip('|'))]
            if all(re.fullmatch(r'\s*:?-{3,}:?\s*', cell) for cell in cells):
                continue
            kind = _table_kind(cells, section == 'glossary')
            if kind:
                table = kind
            elif table and max(table[1:]) < len(cells):
                group, left, right = table
                if cells[left] and cells[right]:
                    if group == 'term':
                        _add_term(terms, cells[left], cells[right], ref, 'documented', safe_text)
                    else:
                        text = cells[left] + ' → ' + cells[right]
                        _add_rule(rules, _in_context(text, section) or 'decision',
                                  text, ref, 'documented', safe_text)
            continue
        table = None
        if pending:
            _add_term(terms, pending, line, ref, 'documented', safe_text)
            pending = None
            continue
        for sentence in re.split(r'(?<=[.!?。])\s+', line, maxsplit=9):
            if pair := _term_pair(sentence, section == 'glossary'):
                _add_term(terms, *pair, ref, 'documented', safe_text)
                continue
            lead, separator, detail = re.split(r'([:：])', sentence, maxsplit=1) if re.search(r'[:：]', sentence) else ('', '', '')
            if separator and (kind := _rule_label(lead)):
                _add_rule(rules, _in_context(detail, kind), detail, ref, 'documented', safe_text)
            else:
                _add_rule(rules, _in_context(sentence, section), sentence, ref, 'documented', safe_text)


def _observed(source, terms, rules, safe_text, visible_lines):
    if source['kind'] == 'tool_result' and source.get('status') != 'returned':
        return
    for line in visible_lines(source.get('text')):
        if fields := _FIELD_NAMES.fullmatch(_plain(line)):
            for name in fields[1].split(',')[:12]:
                _add_term(terms, name, '', [source['id']], 'observed', safe_text)
        elif match := _SOURCE_RULE.fullmatch(line):
            rule = _semantic_rule(match[1])
            if rule:
                _add_rule(rules, rule, match[1], [source['id']], 'observed', safe_text)


def build_domain(sources, facts, safe_text, *, visible_lines=None):
    """Build a glossary and reusable knowledge from a single bounded work packet."""
    if visible_lines is None:
        from work_knowledge import _visible_lines as visible_lines

    terms, rules = {}, {}
    for source in sources:
        if source['kind'] in _DOCUMENT_KINDS:
            _document(source, terms, rules, safe_text, visible_lines)
        elif source['kind'] in ('tool_call', 'tool_result'):
            _observed(source, terms, rules, safe_text, visible_lines)
    for section in ('constraints', 'data'):
        for claim in facts.get(section, []):
            if claim['status'] == 'proposed':
                _add_rule(rules, _semantic_rule(claim['text']), claim['text'], claim['refs'], 'proposed', safe_text)

    documented_counts = Counter(key for key, meaning, _ in terms if meaning)
    definitions = []
    for (key, meaning, _), row in terms.items():
        # Avoid a duplicate schema-only row when the work packet defines this name.
        # Use of the field does not establish the meaning, so keep definition refs.
        if not meaning and documented_counts[key]:
            continue
        if meaning and documented_counts[key] > 1:
            row['conflict'] = True
        definitions.append(row)
    definitions.sort(key=lambda row: not bool(row['meaning']))
    ordered_rules = sorted(rules.values(), key=lambda row: (row['status'] == 'proposed', RULE_KINDS.index(row['kind'])))
    return {'terms': definitions[:MAX_TERMS], 'rules': ordered_rules[:MAX_RULES]}
