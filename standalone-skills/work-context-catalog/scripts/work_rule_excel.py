"""Read bounded XLSX decision formulas. Never run macros, follow links or use cached values."""
from io import BytesIO
import keyword
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError


_XML = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_PKG = '{http://schemas.openxmlformats.org/package/2006/relationships}'
_MB = 1024 * 1024
_TOKEN = re.compile(
    r'''(?P<cell>(?:(?P<sheet>'(?:[^']|'')+'|[\w.]+)!)?\$?(?P<col>[A-Za-z]{1,3})(?P<row>[1-9][0-9]{0,6}))'''
    r'|(?P<word>[a-zA-Z]+)|(?P<num>(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,12})?)'
    r'|(?P<text>"[\w -]{0,16}")|(?P<op><>|>=|<=|[+*/(),=<>-])')
_PREC = {'=': 1, '<>': 1, '<': 1, '>': 1, '<=': 1, '>=': 1, '+': 2, '-': 2, '*': 3, '/': 3}


def _column(name):
    return isinstance(name, str) and re.fullmatch('[A-Z]{1,3}', name) and (len(name) < 3 or name <= 'XFD')


def _sheet_key(name):
    return (name[1:-1].replace("''", "'") if name.startswith("'") and name.endswith("'") else name).casefold()


def _tokens(text, row, sheet, fields):
    if not text or len(text) > 2048:
        raise ValueError
    tokens, pos = [], int(text.startswith('='))
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        match = _TOKEN.match(text, pos)
        if not match or len(tokens) >= 192:
            raise ValueError
        if match['cell']:
            key = (_sheet_key(match['sheet']) if match['sheet'] else sheet, match['col'].upper())
            if int(match['row']) != row or key not in fields:
                raise ValueError
            tokens.append(('value', fields[key]))
        elif match['word']:
            tokens.append(('word', match[0].upper()))
        elif match['op']:
            tokens.append(('op', match[0]))
        else:
            tokens.append(('value', match[0]))
        pos = match.end()
    return tokens + [('end', '')]


def _condition(text, row, sheet, fields):
    """Parse only mapped same-row fields, scalar comparisons and simple Boolean calls."""
    tokens = _tokens(text, row, sheet, fields)
    index = 0

    def accept(symbol):
        nonlocal index
        if tokens[index] == ('op', symbol):
            index += 1
            return True
        return False

    def expr(level=1, depth=0):
        nonlocal index
        if depth > 16:
            raise ValueError
        kind, item = tokens[index]
        index += 1
        if kind == 'value':
            left = item
        elif kind == 'op' and item in ('+', '-'):
            left = '(' + item + expr(4, depth + 1) + ')'
        elif kind == 'op' and item == '(':
            left = expr(1, depth + 1)
            if not accept(')'):
                raise ValueError
        elif kind == 'word' and item in ('TRUE', 'FALSE'):
            if accept('(') and not accept(')'):
                raise ValueError
            left = item.title()
        elif kind == 'word' and item in ('AND', 'OR', 'IF', 'NOT') and accept('('):
            args = [expr(1, depth + 1)]
            while accept(','):
                args.append(expr(1, depth + 1))
            if not accept(')'):
                raise ValueError
            if item in ('AND', 'OR') and len(args) >= 2:
                left = '(' + (' ' + item.lower() + ' ').join(args) + ')'
            elif item == 'NOT' and len(args) == 1:
                left = '(not ' + args[0] + ')'
            elif item == 'IF' and depth == 0 and args[1:] in (['1', '0'], ['True', 'False']):
                left = args[0]
            elif item == 'IF' and depth == 0 and args[1:] in (['0', '1'], ['False', 'True']):
                left = '(not ' + args[0] + ')'
            else:
                raise ValueError
        else:
            raise ValueError
        while tokens[index][0] == 'op' and _PREC.get(tokens[index][1], 0) >= level:
            op = tokens[index][1]
            index += 1
            right = expr(_PREC[op] + 1, depth + 1)
            symbol = {'=': '==', '<>': '!='}.get(op, op)
            left = f'({left} {symbol} {right})'
            if _PREC[op] == 1:
                break
        return left

    value = expr()
    if tokens[index][0] != 'end' or len(value) > 2048:
        raise ValueError
    return value


def _xml(archive, name, limit=_MB):
    part = archive.getinfo(name)
    if (part.flag_bits & 1 or part.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
            or not 0 < part.file_size <= limit):
        raise ValueError
    with archive.open(part) as source:
        raw = source.read(limit + 1)
    if len(raw) != part.file_size or b'\x00' in raw or b'<!' in raw:
        raise ValueError
    raw.decode('utf-8-sig')
    return raw


def _sheets(archive, *, original_names=False):
    names = archive.namelist()
    if len(names) > 4096 or len(set(names)) != len(names):
        raise ValueError
    rels = ET.fromstring(_xml(archive, 'xl/_rels/workbook.xml.rels'))
    book = ET.fromstring(_xml(archive, 'xl/workbook.xml'))
    ids, sheets, labels = {}, {}, {}
    for rel in rels.findall(_PKG + 'Relationship'):
        if rel.get('Type') != _REL + '/worksheet' or rel.get('TargetMode', 'Internal') != 'Internal':
            continue
        target = rel.get('Target', '').removeprefix('/xl/')
        if rel.get('Id') in ids or not re.fullmatch(r'worksheets/[\w.-]+\.xml', target):
            raise ValueError
        ids[rel.attrib['Id']] = 'xl/' + target
    for node in book.findall(_XML + 'sheets/' + _XML + 'sheet'):
        key = node.attrib['name'].casefold()
        target = ids.get(node.get('{' + _REL + '}id'))
        if target:
            if key in sheets or target not in archive.NameToInfo:
                raise ValueError
            sheets[key] = target
            labels[node.attrib['name']] = target
        elif original_names:
            raise ValueError
    if original_names:
        return labels
    return sheets


def _records(xml, path):
    """Keep only the current row or shared-string record in memory."""
    expected = [_XML + part for part in path]
    stack = []
    for event, node in ET.iterparse(BytesIO(xml), events=('start', 'end')):
        if event == 'start':
            stack.append(node)
            if len(stack) > 64:
                raise ValueError
        else:
            if node.tag == expected[-1] and [parent.tag for parent in stack] == expected:
                yield node
                stack[-2].clear()
            elif len(stack) < len(expected) or stack[len(expected) - 1].tag != expected[-1]:
                node.clear()
            stack.pop()


def _read(archive, sheet, column, first, last, fields, representatives=None):
    sheets = _sheets(archive)
    mapped = {}
    for address, name in fields.items():
        if not isinstance(address, str) or not isinstance(name, str):
            raise ValueError
        tab, bang, col = address.rpartition('!')
        key = (_sheet_key(tab) if bang else sheet, col)
        if (key in mapped or key == (sheet, column) or key[0] not in sheets or not _column(col)
                or not name.isidentifier() or name.startswith('_') or keyword.iskeyword(name) or len(name) > 64):
            raise ValueError
        mapped[key] = name
    xml = _xml(archive, sheets[sheet], 32 * _MB)
    address = re.compile(column + '([1-9][0-9]{0,6})')
    results = {}
    for node in _records(xml, ('worksheet', 'sheetData', 'row')):
        for cell in node.iterfind(_XML + 'c'):
            ref = address.fullmatch(cell.get('r', ''))
            if not ref or not first <= (row := int(ref[1])) <= last:
                continue
            formulas = cell.findall(_XML + 'f')
            if row in results or node.get('r') != str(row):
                results[row] = (row, None, '셀 위치 중복 또는 불일치')
            elif not formulas:
                results[row] = (row, None, '수식 없음')
            elif len(formulas) != 1 or formulas[0].get('t', 'normal') != 'normal':
                results[row] = (row, None, '공유 또는 특수 수식 확인 필요')
            else:
                try:
                    text = formulas[0].text
                    value = _condition(text, row, sheet, mapped)
                    results[row] = (row, value, '')
                    # Keep a single original formula per expression, never the cached cell value.
                    # The audit checks the row again after duplicate/invalid cells are removed.
                    if (representatives is not None and len(representatives) < 32
                            and value not in representatives and len(text) < 512
                            and re.fullmatch(r'''[\w \t\n$!()><=+*,./'"-]+''', text)):
                        representatives[value] = (row, text if text.startswith('=') else '=' + text)
                except ValueError:
                    results[row] = (row, None, '수식 구문 또는 참조 범위 확인 필요')
    return [results.get(n, (n, None, '수식 셀 없음')) for n in range(first, last + 1)]


def _validate(data, sheet, first, last, fields):
    if (not isinstance(data, bytes) or len(data) > 16 * _MB or not isinstance(sheet, str)
            or not 1 <= len(sheet) <= 31
            or type(first) is not int or type(last) is not int or not 1 <= first <= last <= 1048576
            or last - first >= 50000 or not isinstance(fields, dict) or not 1 <= len(fields) <= 128):
        raise ValueError('엑셀 파일 크기와 시트, 열, 행 범위 또는 항목 연결을 확인하세요.')


_ERRORS = (BadZipFile, ZlibError, ET.ParseError, KeyError, ValueError, OSError, EOFError, RuntimeError,
           LookupError, OverflowError)


def _preview_formula(cell, row, sheet, col):
    """A short structural hint for binding. read_formulas still checks every row."""
    from work_predicate import parse
    formulas = cell.findall(_XML + 'f')
    if len(formulas) != 1 or formulas[0].get('t', 'normal') != 'normal':
        return None
    text = formulas[0].text or ''
    if len(text) > 2048:
        return None
    fields = {(sheet, c): 'col_' + c for m in _TOKEN.finditer(text)
              if m['col'] and _column(c := m['col'].upper()) and c != col}
    try:
        return parse(_condition(text, row, sheet, fields))[1]
    except ValueError:
        return None


def _discover_table(name, xml):
    # Recognise only a leading text header. Never infer labels from sample data
    # after a numeric row, a formula or a previously recognised header.
    headers, formulas = {}, {}
    binary = {}
    previous = first = last = 0
    for node in _records(xml, ('worksheet', 'sheetData', 'row')):
        number = node.get('r', '')
        if not re.fullmatch('[1-9][0-9]{0,6}', number) or not previous < (row := int(number)) <= 1048576:
            raise ValueError
        previous = row
        seen, labels = set(), {}
        populated = 0
        for cell in node.iterfind(_XML + 'c'):
            match = re.fullmatch('([A-Z]{1,3})([1-9][0-9]{0,6})', cell.get('r', ''))
            if (not match or match[2] != number or not _column(match[1])
                    or match[1] in seen):
                raise ValueError
            col = match[1]
            seen.add(col)
            if not len(cell):
                continue
            populated += 1
            if col in headers and len(cell) == 1 and cell.get('t','n') == 'n':
                value = cell.findtext(_XML + 'v')
                if value in ('0','1'):
                    # Count only complete, literal 0/1 columns. No values leave this scan.
                    counts = binary.setdefault(col, [0, 0])
                    counts[int(value)] += 1
            if cell.find(_XML + 'f') is not None:
                if col not in formulas:
                    if len(formulas) >= 24:
                        raise ValueError
                    formulas[col] = _preview_formula(cell, row, name.casefold(), col)
            elif not first and not headers and row <= 32 and len(cell) == 1:
                if cell.get('t') == 's':
                    idx = cell.findtext(_XML + 'v') or ''
                    if not re.fullmatch('[0-9]{1,7}', idx):
                        raise ValueError
                    labels[col] = int(idx)
                elif cell.get('t') == 'inlineStr':
                    labels[col] = cell.findtext(_XML + 'is/' + _XML + 't') or ''
        if not populated:
            continue
        if len(labels) == populated:
            if len(labels) >= 2:
                headers = labels
            continue
        first = first or row
        last = row
    if formulas:
        if len(headers) > 64 or (last - first + 1) * len(formulas) > 50000:
            raise ValueError
        table = dict(sheet=name, first=first, last=last, headers=headers, formulas=formulas)
        flags = [col for col, counts in binary.items() if all(counts) and sum(counts)==last-first+1]
        if flags:
            table['binary_columns'] = flags
        return table


def discover_sheets(data: bytes) -> list[dict]:
    """Discover only local table labels and same-row condition hints, never cached values."""
    if not isinstance(data, bytes) or len(data) > 16 * _MB:
        raise ValueError('엑셀 파일 크기를 확인하세요.')
    try:
        with ZipFile(BytesIO(data)) as archive:
            tabs = _sheets(archive, original_names=True)
            if (len(tabs) > 24 or len(set(tabs.values())) != len(tabs)
                    or sum(archive.getinfo(p).file_size for p in tabs.values()) > 48 * _MB):
                raise ValueError
            result = []
            for name, path in tabs.items():
                if not re.fullmatch(r'[\w ()-]{1,31}', name):
                    raise ValueError
                tab = _discover_table(name, _xml(archive, path, 32 * _MB))
                if tab:
                    result.append(tab)
            # Resolve only the shared strings that are referenced by a header.
            pending = {v for t in result for v in t['headers'].values() if type(v) is int}
            strings = {}
            if pending:
                sst = _xml(archive, 'xl/sharedStrings.xml', 8 * _MB)
                for i, entry in enumerate(_records(sst, ('sst', 'si'))):
                    if i in pending:
                        strings[i] = entry.findtext(_XML + 't') or ''
            for tab in result:
                headers = tab['headers']
                for col, label in headers.items():
                    text = strings[label] if type(label) is int else label
                    label = ' '.join(text.split())
                    if not re.fullmatch(r'[\w ()%./+-]{1,48}', label):
                        raise ValueError
                    headers[col] = label
                if len(set(v.casefold() for v in headers.values())) != len(headers):
                    raise ValueError
            return result
    except _ERRORS:
        raise ValueError('엑셀 시트, 머리글 중복, 셀 위치와 검사 범위를 확인하세요.') from None


def read_formulas(data: bytes, sheet: str, column: str, first: int, last: int,
                  fields: dict[str, str], *, representatives=None) -> list[tuple[int, str | None, str]]:
    """Return (row, condition or None, reason) for each requested row. No file access."""
    _validate(data, sheet, first, last, fields)
    if not _column(column):
        raise ValueError('수식 열을 확인하세요.')
    try:
        with ZipFile(BytesIO(data)) as archive:
            return _read(archive, sheet.casefold(), column, first, last, fields, representatives)
    except _ERRORS:
        raise ValueError('엑셀 통합 문서 형식과 시트, 항목 연결 또는 읽기 한도를 확인하세요.') from None


def _code(node):
    if node is not None and len(node) == 1 and node[0].tag == _XML + 't':
        value = node[0].text
        if value and re.fullmatch('[A-Za-z가-힣][A-Za-z가-힣0-9_-]{0,15}', value):
            return value


def read_values(data: bytes, sheet: str, first: int, last: int,
                fields: dict[str, str]) -> dict[int, dict[str, int | str]]:
    """Only literal integers and short codes in mapped columns, for local counts."""
    _validate(data, sheet, first, last, fields)
    columns = {k: v for k, v in fields.items() if _column(k) and isinstance(v, str)
               and v.isidentifier() and not v.startswith('_') and len(v) <= 64}
    if not columns:
        return {}
    if len(columns) != len(set(columns.values())) or len(columns) * (last - first + 1) > 500000:
        raise ValueError('입력 열의 중복 이름과 선택한 셀 범위를 확인하세요.')
    results, pending = {}, {}
    try:
        with ZipFile(BytesIO(data)) as archive:
            xml = _xml(archive, _sheets(archive)[sheet.casefold()], 32 * _MB)
            for node in _records(xml, ('worksheet', 'sheetData', 'row')):
                number = node.get('r', '')
                if not re.fullmatch('[1-9][0-9]{0,6}', number) or not first <= (row := int(number)) <= last:
                    continue
                if row in results:
                    raise ValueError
                values = results[row] = {}
                seen = set()
                for cell in node.iterfind(_XML + 'c'):
                    ref = cell.get('r', '')
                    col = ref.removesuffix(number)
                    if col not in columns or not ref.endswith(number):
                        continue
                    if col in seen:
                        raise ValueError
                    seen.add(col)
                    if len(cell) != 1 or cell.find(_XML + 'f') is not None:
                        continue
                    key, kind = columns[col], cell.get('t', 'n')
                    raw = cell.findtext(_XML + 'v') or ''
                    if kind == 'n' and re.fullmatch('-?[0-9]{1,15}', raw):
                        values[key] = int(raw)
                    elif kind == 'inlineStr' and (code := _code(cell.find(_XML + 'is'))):
                        values[key] = code
                    elif kind == 's' and re.fullmatch('[0-9]{1,7}', raw):
                        pending.setdefault(int(raw), []).append((row, key))
            if pending and 'xl/sharedStrings.xml' in archive.NameToInfo:
                table = _xml(archive, 'xl/sharedStrings.xml', 8 * _MB)
                for index, entry in enumerate(_records(table, ('sst', 'si'))):
                    if index in pending and (code := _code(entry)):
                        for row, key in pending[index]:
                            results[row][key] = code
    except _ERRORS:
        raise ValueError('입력 셀의 시트와 파일 형식 또는 읽기 한도를 확인하세요.') from None
    return {row: values for row, values in results.items() if values}
