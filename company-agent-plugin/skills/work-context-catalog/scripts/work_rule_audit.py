"""Local decision checks. Only declared inputs are opened, never imported or executed."""
import ast
import hashlib
from collections import Counter
import json
from pathlib import Path
import re

from work_evidence import _case_text, _case_bytes
from work_predicate import identifier, parse, compare, changed
from work_rule_python import PythonRules, public_values
from work_rule_excel import read_formulas, read_values

STATES = {'match': '식 일치', 'different': '조건 불일치', 'unknown': '확인 필요'}
NOTE = ('지정한 판단 기준과 구현식을 비교했습니다. 한 행씩 적용한 결과가 달라지는 건수는 엑셀의 입력값 기준입니다. '
        '표시한 범위 밖의 코드, 셀, 최종 보고서 수치는 별도 확인이 필요합니다.')


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _name(name, suffix):
    if not isinstance(name, str) or not re.fullmatch(r'[\w -]{1,60}\.' + suffix, name):
        raise ValueError
    if name.split('.')[0].upper().rstrip() in {'CON', 'NUL', 'AUX', 'PRN'} or re.match(r'(?i)(COM|LPT)\d', name):
        raise ValueError
    return name


def _config(folder):
    if not folder.name or '..' in folder.parts or str(folder).startswith(('\\\\', '//')):
        raise ValueError
    cfg = json.loads(_case_text(folder, '판단기준.json', 65536), object_pairs_hook=_unique)
    if (not isinstance(cfg, dict) or set(cfg) - {'title', 'program', 'book', 'sheet', 'first', 'last', 'fields', 'rules'}
            or not isinstance(cfg.get('rules'), dict) or not 1 <= len(cfg['rules']) <= 24
            or not isinstance(cfg.get('title'), str) or not re.fullmatch(r'[\w ()-]{1,60}', cfg['title'])):
        raise ValueError
    for key, rule in cfg['rules'].items():
        if (not re.fullmatch(r'D[1-9]\d?', key) or not isinstance(rule, dict)
                or not ('python' in rule or 'excel' in rule) or 'expect' not in rule
                or set(rule) - {'expect', 'python', 'excel', 'line', 'when'}
                or ('line' in rule and (type(rule['line']) is not int or not 1 <= rule['line'] <= 10000))):
            raise ValueError
    if any('python' in r for r in cfg['rules'].values()):
        cfg['program'] = _name(cfg.get('program', 'analysis.py'), 'py')
    count = sum('excel' in r for r in cfg['rules'].values())
    if count:
        cfg['book'] = _name(cfg.get('book', '검증.xlsx'), 'xlsx')
        if (not isinstance(cfg.get('sheet'), str) or not re.fullmatch(r'[\w ()-]{1,31}', cfg['sheet'])
                or any(type(cfg.get(k)) is not int for k in ('first', 'last'))
                or not 1 <= cfg['first'] <= cfg['last'] <= 1048576 or (cfg['last'] - cfg['first'] + 1)*count > 50000
                or not isinstance(cfg.get('fields'), dict) or not 1 <= len(cfg['fields']) <= 32
                or not all(identifier(v) for v in cfg['fields'].values())
                or len(set(cfg['fields'].values())) != len(cfg['fields'])):
            raise ValueError
        for r in cfg['rules'].values():
            if 'excel' in r and (not isinstance(r['excel'], str) or not re.fullmatch('[A-Z]{1,3}', r['excel'])):
                raise ValueError
    return cfg


def _delta(left, right):
    def atoms(text):
        return [ast.unparse(n) for n in ast.walk(ast.parse(text, mode='eval')) if isinstance(n, ast.Compare)]
    a, b = atoms(left), atoms(right)
    old, new = list((Counter(a)-Counter(b)).elements()), list((Counter(b)-Counter(a)).elements())
    return f'{old[0]} → {new[0]}' if len(old) == len(new) == 1 else f'{left} → {right}'


def _place(col, rows):
    ranges = []
    for i in rows:
        if ranges and i == ranges[-1][1]+1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    parts = [f'{col}{i}' + (f':{col}{j}' if i != j else '') for i, j in ranges[:4]]
    if len(ranges) > 4:
        parts.append(f'외 {len(ranges)-4}구간')
    return ', '.join(parts)


def _public_column(address):
    if not re.fullmatch(r'(?:[\w ()-]{1,31}!)?[A-Z]{1,3}', address):
        return False
    # An explicitly mapped second sheet may have a different name from the audited sheet.
    tab = address.rpartition('!')[0]
    return not tab or all(identifier(word) and not re.search(r'\d{5}', word)
                          for word in re.findall(r'\w+', tab))


def _run(folder, cfg=None):
    cfg = _config(folder) if cfg is None else cfg
    rules = cfg['rules']
    report = {'title': cfg['title'], 'checks': [], 'structure': {}}
    if cfg.get('review'):
        report['checks'].append(dict(id='-', source='입력', place='대화 요청', count=1, state='unknown', reason=cfg['review']))
        return report
    lines = []
    if any('line' in rule for rule in rules.values()):
        lines = _case_text(folder, '업무서.md', 128*1024).splitlines()
    program = book = None
    values = {}
    if any('python' in r for r in rules.values()):
        try:
            source = _case_text(folder, cfg['program'], 1024*1024)
            if 'hashes' in cfg and cfg['hashes'].get(cfg['program']) != hashlib.sha256(source.replace('\r\n','\n').encode()).hexdigest():
                raise ValueError
            program = PythonRules(source, definitions=cfg.get('definitions_only',False))
            if cfg.get('compare_versions'):
                from work_rule_python import comparison_shape
                report['shape'] = comparison_shape(source)
            report['structure'] = program.summary()
        except ValueError:
            pass
    if any('excel' in r for r in rules.values()):
        try:
            book = _case_bytes(folder, cfg['book'], 16*1024*1024)
            if 'hashes' in cfg and cfg['hashes'].get(cfg['book']) != hashlib.sha256(book).hexdigest():
                raise ValueError
            values = read_values(book, cfg['sheet'], cfg['first'], cfg['last'], cfg['fields'])
        except ValueError:
            pass

    for key, r in rules.items():
        evidence = {k:r[k] for k in ('quote','origin') if k in r}
        if r.get('review'):
            report['checks'].append(dict(id=key, source='입력', place='대화 요청', count=1, state='unknown',
                                         reason=r['review'], **evidence))
            continue
        try:
            expected, label = parse(r['expect'], request=True)
            when, gate = parse(r['when'], request=True) if 'when' in r else (None, '')
            if 'line' in r:
                if r['line'] > len(lines) or not re.match(r'\|\s*' + key + r'\s*\|', lines[r['line']-1].strip()):
                    raise ValueError
        except ValueError:
            report['checks'].append(dict(id=key, state='unknown', source='판단기준.json', place=key,
                                         reason='요청 조건 형식 또는 업무서의 판단 번호와 행을 확인하세요.', count=1))
            continue

        def add(source, place, expr=None, rows=None, reason='', original=None):
            check = dict(id=key, source=source, place=place, expect=label, line=r.get('line'), gate=gate,
                         count=len(rows) if rows else 1, state='unknown', reason=reason, **evidence)
            report['checks'].append(check)
            if original and source == 'Python':
                line, snippet = original
                check.update(source_location=f"{cfg['program']} {line}행", source_text=snippet)
            if expr is None:
                return
            try:
                actual, text = parse(expr)
            except ValueError:
                check['reason'] = '지원하지 않는 조건식입니다.'
                return
            tree = ast.parse(text, mode='eval')
            if not public_values(tree):
                check['reason'] = '공개할 수 있는 변수명과 분류값인지 확인하세요.'
                return
            check['actual'] = text
            excel = source == 'Excel'
            names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            mapped = cfg.get('fields') if 'book' in cfg else None
            columns = {k:v for k,v in (mapped.items() if isinstance(mapped, dict) else ())
                       if isinstance(v, str) and v in names}
            if columns and all(_public_column(k) for k in columns):
                check['fields'] = columns
            if original and excel and original[0] in rows and 'fields' in check:
                number, formula = original
                check.update(source_location=f"{cfg['book']} / {cfg['sheet']}!{r['excel']}{number}",
                             source_text=formula)
            state, example = compare(expected, actual, excel=excel)
            if actual != expected:
                check['delta'] = _delta(label, text)
                checks = rows if rows else values
                impacts = Counter(changed(expected, actual, values.get(i, {}), when, excel=excel) for i in checks)
                measured = impacts[True] + impacts[False]
                if measured:
                    check.update(impact=impacts[True], measured=measured)
                    if when:
                        raw = Counter(changed(expected, actual, values.get(i, {}), excel=excel) for i in checks)
                        check.update(raw_impact=raw[True], raw_measured=raw[True]+raw[False])
                    if impacts[True]:
                        state, example = 'different', ''
                if not measured and state == 'different':
                    example = '입력값 기준 영향은 미확인입니다.'
            check.update(state=state, reason=example if state == 'unknown' or example.startswith('입력값') else '')

        if 'python' in r:
            original = None
            try:
                if not program or not isinstance(r['python'], str):
                    raise ValueError
                original = program.evidence(r['python'])
                line, expr = program.find(r['python'])
                add('Python', f"{cfg['program']} {line}행", expr, original=original)
            except ValueError:
                add('Python', cfg['program'], reason='파일, 구문 또는 판단 위치를 확인하세요.', original=original)
        if 'excel' in r:
            col = r['excel']
            if not col or not cfg['fields']:
                add('Excel', cfg['book'], reason='요청에 해당하는 수식 열과 입력 열 연결을 확인하세요.')
                continue
            try:
                if not book:
                    raise ValueError
                representatives = {}
                items = read_formulas(book, cfg['sheet'], col, cfg['first'], cfg['last'], cfg['fields'],
                                      representatives=representatives)
            except ValueError:
                add('Excel', cfg['book'], reason='파일, 시트, 행 범위와 열 연결을 확인하세요.')
                continue
            groups = {}
            for i, expr, issue in items:
                if (expr, issue) not in groups and len(groups) >= 32:
                    expr, issue = None, '서로 다른 식이 32개를 넘었습니다. 범위를 좁혀 주세요.'
                groups.setdefault((expr, issue), []).append(i)
            for (expr, issue), rows in groups.items():
                add('Excel', cfg['book'] + ' / ' + cfg['sheet'] + '!' + _place(col, rows), expr, rows, issue,
                    original=representatives.get(expr))
    return report


def decision_summary(reports):
    # One requested decision can cover Python, Excel and several variants of the same formula.
    ids = {(i, c['id']) for i, r in enumerate(reports) for c in r['checks'] if c['id'] != '-'}
    groups = sum(len(r['checks']) for r in reports)
    return f'업무 {len(reports)}개 / 판단 기준 {len(ids)}개 / 코드와 수식 대조 {groups}건'


def audit(folders, configs=None):
    reports = []
    for i, raw in enumerate(folders, 1):
        try:
            reports.append(_run(Path(raw).absolute(), configs[i-1] if configs else None))
        except (ValueError, OSError, TypeError, RecursionError, OverflowError):
            reports.append({'title': f'{i}번째 업무', 'structure': {}, 'checks': [
                dict(id='-', source='입력', place='대화 요청' if configs else '판단기준.json', count=1, state='unknown',
                     reason='폴더와 기준 파일의 형식, 지정 범위를 확인하세요.')]})
        # Reference inputs in argument order, without exposing private folder paths.
        reports[-1]['input'] = i
        if configs and configs[i-1].get('provenance'):
            reports[-1]['provenance'] = configs[i-1]['provenance']
        if configs and configs[i-1].get('decision_context'):
            reports[-1]['decision_context'] = configs[i-1]['decision_context']
    checks = [c for r in reports for c in r['checks']]
    issues = []
    for r in reports:
        for c in r['checks']:
            if c['state'] != 'match':
                impact = f" / {c['impact']}행 차이" if 'impact' in c else ''
                if 'raw_measured' in c:
                    impact = f" / 선행 조건 적용 {c['measured']}행 중 {c['impact']}행 차이"
                issues.append(f"{STATES[c['state']]} [입력{r['input']}] {r['title']} {c['id']} {c['place']} / " + (c.get('delta') or c['reason']) + impact)
    counts = Counter(c['state'] for c in checks)
    # Details stay in local reports. Truncation never changes status or totals.
    note = dict(logic_status='review_required' if issues else 'matched', decision_summary=decision_summary(reports),
                total_groups=len(checks), mismatches=counts['different'],
                unresolved=counts['unknown'], matched_groups=counts['match'],
                formula_cells=sum(c['count'] for c in checks if c['source']=='Excel' and 'actual' in c),
                issues=[s[:148] for s in issues[:6]], omitted_issues=max(len(issues)-6, 0))
    return reports, note
