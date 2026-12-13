"""Read an explicitly selected procedure sheet as evidence, never executable logic."""
import re
import unicodedata
import hashlib


_HEADER = ('판단 ID', '직전 단계', '조건', '참일 때', '거짓일 때', '참 이동', '거짓 이동')
_EXITS = {'END', 'HOLD'}
_UNSAFE = re.compile(
    r'://|\bwww\.|(?:https?|file|javascript|data|mailto):|@|\\|\x60|!\[|\]\s*\('
    r'|<(?:[!/]|[a-z][a-z0-9-]*(?:\s[^<>]*)?/?>)|&#|%%\s*\{'
    r'|비밀번호|패스워드|인증키|토큰|사번|주민번호|비밀\s*키|access[_ -]?key|api[_ -]?key'
    r'|secret|password|passwd|token\b|authorization|bearer\s|cookie\b|private[_ -]?key'
    r'|(?:sk-|ghp_|github_pat_|AKIA|eyJ)[\w-]{6,}|[a-z0-9_+=-]{32,}|(?:\d[ .-]?){10}\d'
    r'|(?:이전|모든|시스템)\s*(?:지시|지침|명령|프롬프트)|(?:무시|우회)하|ignore\s+(?:prior|previous)'
    r'|__\w+__|\$\(|\b(?:eval|exec|system|open|require|import|subprocess|fetch|alert)\s*\('
    r'|\b(?:sudo|curl|wget|powershell|cmd\.exe|npm|npx|pip|sh|bash|chmod|pwsh|import|from)\s+',
    re.I)


def _validate_graph(steps, decisions):
    """Require unambiguous destinations and at least one possible exit from each node."""
    edges = {s['id']: {f'S{i+1}' if i < len(steps) else 'END'} for i, s in enumerate(steps, 1)}
    roots = set()
    for gate in decisions:
        parent = gate['predecessor']
        if parent not in edges or parent in roots:
            raise ValueError(f"{gate['id']}의 직전 단계가 누락되거나 중복됐습니다.")
        if parent.startswith('S'):
            roots.add(parent)
            edges[parent] = {gate['id']}
        elif gate['id'] not in edges[parent]:
            raise ValueError(f"{parent}에서 {gate['id']}로 이어지는 경로가 없습니다.")
        edges[gate['id']] = {p['target'] for p in gate['paths']}
    for node, targets in edges.items():
        if targets - edges.keys() - _EXITS or node in targets:
            raise ValueError(f'{node}의 이동 대상이 없거나 자기 자신을 가리킵니다.')
    reached, pending = set(), ['S1']
    while pending:
        node = pending.pop()
        if node not in reached:
            reached.add(node)
            pending.extend(edges.get(node, ()))
    if edges.keys() - reached:
        raise ValueError('업무서에 시작점에서 도달할 수 없는 단계가 있습니다.')
    exits = set(_EXITS)
    while more := {k for k, v in edges.items() if k not in exits and v & exits}:
        exits.update(more)
    if edges.keys() - exits:
        raise ValueError('종료 또는 보류로 이어지는 경로가 없는 반복이 있습니다.')


def _decision(cells, number, anchors):
    key, parent, condition, yes, no, positive, negative = cells
    if key != f'D{len(anchors)+1}' or len(anchors) >= 24:
        raise ValueError(f'업무서 {number}행의 판단 번호를 확인하세요. D1부터 D24까지 순서대로 씁니다.')
    after = anchors.get(parent)
    if not after and re.fullmatch('S[1-9][0-9]?', parent):
        after = parent
    if not after:
        raise ValueError(f'업무서 {number}행의 직전 단계가 올바르지 않습니다.')
    anchors[key] = after
    paths = []
    for answer, action, target in (('참', yes, positive), ('거짓', no, negative)):
        if not re.fullmatch(r'[SD][1-9][0-9]?|END|HOLD', target):
            raise ValueError(f'업무서 {number}행의 이동 대상 형식을 확인하세요.')
        if target in _EXITS:
            kind = 'review' if target == 'HOLD' else 'stop'
        elif int(target[1:]) <= int((after if target.startswith('S') else key)[1:]):
            kind = 'repeat'
        else:
            kind = 'next'
        paths.append(dict(label=answer, action=action, kind=kind, target=target))
    return dict(id=key, after=after, predecessor=parent, condition=condition,
                basis='업무서 기준', refs=[f'업무서 L{number}'], paths=paths)


def fingerprint(text):
    return hashlib.sha256(text.removeprefix('\ufeff').replace('\r\n', '\n').strip().encode('utf-8')).hexdigest()


def recorded_spec(content):
    """Accept only a complete numbered Read response or plain Markdown. No file lookup."""
    if isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict):
        content = content[0].get('text') if content[0].get('type') == 'text' else ''
    if not isinstance(content, str) or len(content) > 65536 or '## 판단 기준' not in content:
        return
    numbered = re.match(r'[ ]*1(→|\t)', content)
    if numbered:
        lines = []
        for line in content.splitlines():
            if not line.strip():
                continue
            number, sep, value = line.partition(numbered[1])
            if not sep or number.strip() != str(len(lines) + 1):
                return
            lines.append(value)
        content = '\n'.join(lines)
    try:
        flow = parse_spec(content)
    except ValueError:
        return
    titles = re.findall(r'^# ([^\r\n]{1,120})$', content.replace('\r\n', '\n').removeprefix('\ufeff'), re.M)
    if len(titles) == 1 and titles[0].strip():
        return titles[0].strip(), flow, fingerprint(content)


def parse_spec(text: str) -> dict:
    """Parse explicit stages, a binary decision table and optional knowledge bullets."""
    if not isinstance(text, str) or not 1 <= len(text) <= 32768:
        raise ValueError('업무서는 1~32,768자 범위의 텍스트여야 합니다.')
    text = text.removeprefix('\ufeff')
    if any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') and c not in '\n\r\t' for c in text):
        raise ValueError('업무서에 표시할 수 없는 제어 문자가 있습니다.')
    steps, decisions, knowledge = [], [], []
    anchors, sections = {}, set()
    section, table = '', 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if len(line) > 1024 or _UNSAFE.search(unicodedata.normalize('NFKC', line)):
            raise ValueError(f'업무서 {number}행에 긴 문장, 민감 정보, 외부 주소 또는 코드 형식이 있습니다.')
        if line.startswith('## '):
            section = line[3:].strip()
            if section in ('업무 단계', '업무 지식', '판단 기준') and section in sections:
                raise ValueError(f'업무서 {number}행에 중복된 구역이 있습니다.')
            sections.add(section)
            continue
        refs = [f'업무서 L{number}']
        if line.startswith('|'):
            cells = tuple(s.strip() for s in line[1:-1].split('|'))
            if not line.endswith('|') or len(cells) != len(_HEADER) or not all(cells):
                raise ValueError(f'업무서 {number}행의 판단표에 빈 칸 또는 열 수 오류가 있습니다.')
            if table == 0:
                if cells != _HEADER:
                    raise ValueError('업무서의 판단표 제목과 열 순서를 확인하세요.')
            elif table == 1:
                if not all(re.fullmatch(r':?-{3,}:?', c) for c in cells):
                    raise ValueError('업무서의 판단표 구분선을 확인하세요.')
            else:
                decisions.append(_decision(cells, number, anchors))
            table += 1
        elif section == '업무 단계':
            match = re.fullmatch(r'S([1-9][0-9]?)\.\s+(.+)', line)
            if not match or int(match[1]) != len(steps)+1 or len(steps) >= 24:
                raise ValueError(f'업무서 {number}행의 업무 단계를 확인하세요. S1부터 S24까지 순서대로 씁니다.')
            steps.append(dict(id='S' + match[1], label=match[2], status='업무서 기준', refs=refs))
        elif section == '업무 지식':
            if not line.startswith('- ') or len(knowledge) >= 24:
                raise ValueError(f'업무서 {number}행의 업무 지식은 최대 24개, 한 줄에 한 항목씩 적으세요.')
            knowledge.append(dict(label='업무 기준', text=line[2:].strip(), basis='업무서', refs=refs, decision=''))
        elif section == '판단 기준' or re.match(r'^[SD][0-9]+[.| ]', line):
            raise ValueError(f'업무서 {number}행에서 업무 단계 또는 판단표 형식을 확인하세요.')
    if not steps or not decisions:
        raise ValueError('업무서에 업무 단계와 판단표가 모두 필요합니다.')
    _validate_graph(steps, decisions)
    return dict(steps=steps, decisions=decisions, knowledge=knowledge, omitted=0)
