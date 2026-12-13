"""Extract local decision predicates without executing or importing the inspected program."""
import ast
import hashlib
import os
import re
from collections import defaultdict
from pathlib import Path

from work_predicate import identifier, parse


_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_LOOP = (ast.For, ast.AsyncFor, ast.While)
_STOP = (ast.Return, ast.Raise, ast.Break, ast.Continue)
_PRIVATE = re.compile(r'auth|credential|session|private|bearer|^pin$|pin_code|pwd|environ|email|phone|address|'
                      r'계정|연락처|이메일|주민번호', re.I)
_OPS = {
    'read_csv': 'CSV 읽기', 'DictReader': 'CSV 읽기', 'read_excel': '엑셀 읽기',
    'merge': '표 결합', 'join': '표 결합', 'concat': '표 연결',
    'groupby': '그룹별 집계', 'agg': '그룹별 집계', 'Counter': '건수 집계',
    'query': '조건 조회', 'drop_duplicates': '중복 제거', 'fillna': '누락값 처리',
    'sort_values': '정렬', 'sorted': '정렬', 'upper': '대문자 변환', 'strip': '공백 제거',
    'writerows': '행 저장', 'to_csv': 'CSV 저장', 'to_excel': '엑셀 저장', 'to_html': 'HTML 작성',
}


def _trace(stmt):
    """Only bind the documented trace shape, including the polarity of its answer."""
    call = stmt.value if isinstance(stmt, ast.Expr) else None
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr == 'append' and isinstance(call.func.value, ast.Name)
            and call.func.value.id == 'trace' and len(call.args) == 1
            and isinstance(call.args[0], (ast.Tuple, ast.List))):
        return None, None
    row = call.args[0].elts
    if len(row) != 4 or not isinstance(row[1], ast.Constant) or not isinstance(row[1].value, str):
        return None, None
    answer = row[3]
    if (isinstance(answer, ast.IfExp) and isinstance(answer.test, ast.Name)
            and isinstance(answer.body, ast.Constant) and answer.body.value == '참'
            and isinstance(answer.orelse, ast.Constant) and answer.orelse.value == '거짓'):
        return row[1].value, answer.test.id
    return row[1].value, None


def _public(name):
    return bool(identifier(name) and not _PRIVATE.search(name))


def _inline_condition(stmt, guard):
    """A logged expression can serve as evidence only if the very next branch tests it."""
    if not isinstance(guard, ast.If) or stmt.value.keywords:
        return
    answer = stmt.value.args[0].elts[3]
    if (isinstance(answer, ast.IfExp) and isinstance(answer.body, ast.Constant)
            and answer.body.value == '참' and isinstance(answer.orelse, ast.Constant)
            and answer.orelse.value == '거짓' and ast.dump(answer.test) == ast.dump(guard.test)):
        return guard.lineno, guard.test


def _retry_pair(body):
    """Recognize a two-guard retry loop, without extrapolating from adjacent trace IDs."""
    traces = [(i, key) for i, stmt in enumerate(body) if (key := _trace(stmt)[0])]
    if len(traces) != 2:
        return
    (first, parent), (last, child) = traces
    if (first < 1 or last != first + 3 or last + 2 >= len(body) or parent == child
            or not all(re.fullmatch(r'D[1-9]\d{0,3}', key) for key in (parent, child))):
        return
    left, right = body[first].value.args[0].elts, body[last].value.args[0].elts
    if not all(isinstance(left[k], ast.Name) and isinstance(right[k], ast.Name)
               and left[k].id == right[k].id for k in (0, 2)):
        return
    row_id, counter = left[0].id, left[2].id
    exit1, exit2 = body[first+1], body[last+1]
    if (not all(isinstance(guard, ast.If) and not guard.orelse and isinstance(guard.body[-1], ast.Break)
                for guard in (exit1, exit2))
            or not isinstance(exit1.test, ast.UnaryOp) or not isinstance(exit1.test.op, ast.Not)
            or not isinstance(exit2.test, ast.Name)):
        return
    # _binding and prerequisites check that each flag was assigned, logged, then tested.
    limit = body[last-1]
    if not isinstance(limit, (ast.Assign, ast.AnnAssign)):
        return
    expr = limit.value
    if not (isinstance(expr, ast.Compare) and len(expr.ops) == 1
            and isinstance(expr.ops[0], (ast.GtE, ast.Gt))
            and isinstance(expr.left, ast.Name) and expr.left.id == counter
            and isinstance(expr.comparators[0], ast.Constant)
            and type(expr.comparators[0].value) is int and expr.comparators[0].value >= 0):
        return
    changes = [stmt for stmt in body[last+2:] if isinstance(stmt, ast.AugAssign)
               and isinstance(stmt.target, ast.Name) and stmt.target.id == counter
               and isinstance(stmt.op, ast.Add) and isinstance(stmt.value, ast.Constant)
               and type(stmt.value.value) is int and stmt.value.value == 1]
    if len(changes) != 1 or not _public(counter) or counter == row_id:
        return
    # Conditional data refresh is fine; extra exits, a reset or another loop are ambiguous.
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, _STOP) and node not in (exit1.body[-1], exit2.body[-1]):
                return
            if isinstance(node, _LOOP + _FUNCTION + (ast.Try, ast.With, ast.ClassDef, ast.Match)):
                return
            if (isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
                    and node.id in (counter, row_id) and node is not changes[0].target):
                return
    return 'trace:' + child, 'trace:' + parent


def public_values(expr):
    """Only ordinary variable names and short category codes can enter a report."""
    return not any((isinstance(n, ast.Name) and not _public(n.id))
                   or (isinstance(n, ast.Constant) and isinstance(n.value, str)
                       and (len(n.value) > 8 or _PRIVATE.search(n.value) or re.search(r'\d{5}', n.value)))
                   for n in ast.walk(expr))


def _hint(expr):
    """Summarize column names and scalar arithmetic, never source lines or sample values."""
    if isinstance(expr, ast.Name) and _public(expr.id):
        return expr.id
    if (isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Name) and _public(expr.value.id)
            and isinstance(expr.slice, ast.Constant) and _public(expr.slice.value)):
        return expr.slice.value
    if isinstance(expr, ast.Call) and not expr.keywords:
        if (isinstance(expr.func, ast.Attribute) and expr.func.attr in ('upper', 'lower', 'strip')
                and not expr.args):
            return _hint(expr.func.value)
        if isinstance(expr.func, ast.Name):
            if expr.func.id in ('int', 'float', 'str') and len(expr.args) == 1:
                return _hint(expr.args[0])
            if expr.func.id in ('abs', 'min', 'max') and 1 <= len(expr.args) <= 3:
                return expr.func.id + '(' + ','.join(_hint(arg) for arg in expr.args) + ')'
    if isinstance(expr, ast.BinOp):
        op = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/', ast.FloorDiv: '//'}.get(type(expr.op))
        if op:
            return '(' + _hint(expr.left) + op + _hint(expr.right) + ')'
    if isinstance(expr, ast.Constant) and type(expr.value) is int and expr.value in (0, 1, 10, 100, 1000, 10000):
        return str(expr.value)
    raise ValueError


def _aliases(bindings, target, value):
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
        if len(target.elts) == len(value.elts):
            for k, v in zip(target.elts, value.elts):
                _aliases(bindings, k, v)
    elif isinstance(target, ast.Name) and _public(target.id):
        bindings.pop(target.id, None)
        if isinstance(value, ast.Constant) or len(bindings) >= 128:
            return
        try:
            hint = _hint(value)
        except ValueError:
            if value is not None and any(
                (isinstance(n, ast.Name) and not _public(n.id))
                or (isinstance(n, ast.Attribute) and not _public(n.attr))
                or (isinstance(n, ast.Constant) and isinstance(n.value, str) and not _public(n.value))
                for n in ast.walk(value)
            ):
                bindings[target.id] = None
            return
        if bindings.get(hint, '') is None:
            bindings[target.id] = None
            return
        if hint != target.id and len(hint) <= 64:
            bindings[target.id] = hint


class PythonRules:
    """Index unambiguous branch sites. A match describes source, never proof of execution."""

    def __init__(self, code: str, *, definitions=False, case_only=False):
        if not isinstance(code, str) or not 0 < len(code) <= 512 * 1024:
            raise ValueError('Python 코드 분량을 확인하세요.')
        self._code = code.removeprefix('\ufeff')
        self._case_only = case_only
        self._lines = None
        try:
            tree = ast.parse(self._code)
        except (SyntaxError, ValueError, OverflowError, RecursionError, UnicodeError, MemoryError):
            raise ValueError('Python 구문을 확인할 수 없습니다.') from None
        self._sites = defaultdict(list)
        self._hints = {}
        self._requires = {}
        self._retries = {}
        self._summary = dict(branches=0, loops=0, functions=0)
        ops, calls = {}, set()
        imports = {alias.asname or alias.name: alias.name for node in tree.body
                   if isinstance(node, ast.ImportFrom) and node.module in ('collections', 'csv', 'pandas')
                   for alias in node.names if alias.name in _OPS}
        stack = [(tree, 0)]
        count = 0
        while stack:
            node, depth = stack.pop()
            count += 1
            if count > 40000 or depth > 80:
                raise ValueError('Python 코드 구조가 분석 범위를 넘었습니다.')
            stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
            self._summary['branches'] += isinstance(node, (ast.If, ast.IfExp))
            self._summary['loops'] += isinstance(node, _LOOP)
            self._summary['functions'] += isinstance(node, _FUNCTION)
            if isinstance(node, ast.Call):
                fn = node.func
                operation = None
                if isinstance(fn, ast.Name):
                    calls.add(fn.id)
                    operation = imports.get(fn.id)
                elif isinstance(fn, ast.Attribute) and fn.attr in _OPS:
                    if fn.attr == 'join' and (not isinstance(fn.value, ast.Name) or fn.value.id == 'path'):
                        continue  # os.path.join and separators are not table joins
                    operation = fn.attr
                if operation:
                    label = _OPS[operation]
                    position = (node.end_lineno, node.end_col_offset)
                    ops[label] = min(position, ops.get(label, position))
        self._summary['operations'] = sorted(ops, key=ops.get)
        self._index(tree.body, calls)
        if definitions and not self.candidates():
            # Plain library modules may have no local caller. Only compare the
            # explicit line in an unambiguous, top-level function definition.
            funcs = [n for n in tree.body if isinstance(n, _FUNCTION)]
            for fn in funcs:
                if (fn.name not in calls and not fn.decorator_list and _public(fn.name)
                        and sum(f.name == fn.name for f in funcs) == 1):
                    self._index(fn.body, calls)
                    self._summary['definitions_only'] = True

    def _index(self, body, calls, incoming=None):
        # Only straight-line bindings within a single block are safe to associate.
        aliases = dict(incoming or {})
        previous = None
        for i, stmt in enumerate(body):
            if isinstance(stmt, _STOP):
                break
            if isinstance(stmt, ast.ClassDef) or (isinstance(stmt, _FUNCTION) and stmt.name not in calls):
                continue
            if isinstance(stmt, (ast.If, ast.While)):
                if isinstance(stmt.test, ast.Constant):
                    self._index(stmt.body if stmt.test.value else stmt.orelse, calls, aliases)
                    if isinstance(stmt, ast.While) and stmt.test.value is True and not stmt.orelse:
                        pair = _retry_pair(stmt.body)
                        if pair:
                            self._retries[pair[0]] = pair[1]
                    if isinstance(stmt, ast.While) and stmt.test.value and not any(
                            isinstance(n, ast.Break) for n in ast.walk(stmt)):
                        break
                    continue
                keyword = 'if' if isinstance(stmt, ast.If) else 'while'
                self._sites[f'{keyword}@{stmt.lineno}'].append((stmt.lineno, stmt.test))
                self._record_hints(stmt.test, aliases)
            decision, _ = _trace(stmt)
            if decision:
                binding = self._binding(body, i - 1) if i else None
                if self._case_only and not binding and i + 1 < len(body):
                    binding = _inline_condition(stmt, body[i+1])
                if self._case_only and stmt.value.keywords:
                    binding = None
                self._sites['trace:' + decision].append(binding)
                # A straight-line negative guard must exit before the next decision.
                # Adjacency alone, a log statement, pass or an else arm are not proof.
                if binding and previous and previous[0] == i - 3:
                    guard = body[i-2]
                    if (isinstance(guard, ast.If) and not guard.orelse
                            and isinstance(guard.test, ast.UnaryOp) and isinstance(guard.test.op, ast.Not)
                            and isinstance(guard.body[-1], _STOP)):
                        self._requires['trace:' + decision] = previous[1]
                previous = (i, 'trace:' + decision) if binding else None
                # The third field of the documented id,decision,round,answer row is the retry counter.
                counter = stmt.value.args[0].elts[2]
                if (binding and isinstance(counter, ast.Name) and _public(counter.id)
                        and self._hints.get(binding[1], '') is not None):
                    self._record_hints(binding[1], {**aliases, counter.id: 'trace.round'})
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                match = self._binding(body, i)
                if match:
                    target = stmt.target if isinstance(stmt, ast.AnnAssign) else stmt.targets[0]
                    self._sites[target.id].append(match)
                    self._sites[f'{target.id}@{stmt.lineno}'].append(match)
                    self._record_hints(stmt.value, aliases)
                if isinstance(stmt, ast.AnnAssign) or len(stmt.targets) == 1:
                    _aliases(aliases, stmt.target if isinstance(stmt, ast.AnnAssign) else stmt.targets[0], stmt.value)
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                aliases.pop(stmt.target.id, None)
            for field in ('body', 'orelse', 'finalbody'):
                nested = getattr(stmt, field, None)
                if isinstance(nested, list):
                    self._index(nested, calls, None if isinstance(stmt, _FUNCTION) else aliases)
            for branch in (*getattr(stmt, 'handlers', ()), *getattr(stmt, 'cases', ())):
                self._index(branch.body, calls, aliases)

    def _record_hints(self, expr, aliases):
        if not aliases or expr is None:
            return
        names = dict.fromkeys(n.id for n in ast.walk(expr) if isinstance(n, ast.Name))
        parts = []
        for name in names:
            if name in aliases:
                if aliases[name] is None:
                    self._hints[expr] = None
                    return
                part = f'{name}={aliases[name]}'
                if len('; '.join(parts + [part])) <= 128:
                    parts.append(part)
        self._hints[expr] = '; '.join(parts)

    def candidates(self) -> list[dict]:
        """Return a compact index of comparable decisions for the request interpreter."""
        result, seen = [], set()
        for selector in sorted(self._sites, key=lambda k: not k.startswith('trace:')):
            if not selector.startswith('trace:') and ('@' not in selector or not _public(selector.split('@')[0])):
                continue
            try:
                line, text = self.find(selector)
                _, expr = parse(text)
            except ValueError:
                continue
            node = self._sites[selector][0][1]
            if node in seen or self._hints.get(node, '') is None or not any(
                    isinstance(n, ast.Compare) for n in ast.walk(node)):
                continue
            if not public_values(node):
                continue
            seen.add(node)
            result.append(dict(selector=selector, line=line, expr=expr, hints=self._hints.get(node, '')))
            if len(result) == 24:
                break
        return result

    @staticmethod
    def _binding(body, i):
        assignment = body[i]
        if isinstance(assignment, ast.AnnAssign):
            target = assignment.target
        elif isinstance(assignment, ast.Assign) and len(assignment.targets) == 1:
            target = assignment.targets[0]
        else:
            return
        if not isinstance(target, ast.Name) or i + 1 >= len(body):
            return
        offset = i + 1
        key, name = _trace(body[offset])
        if key:
            if name != target.id:
                return
            offset += 1
        if offset >= len(body) or not isinstance(body[offset], (ast.If, ast.While)):
            return
        test = body[offset].test
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            test = test.operand
        if isinstance(test, ast.Name) and test.id == target.id:
            return assignment.lineno, assignment.value

    def summary(self) -> dict:
        return {**self._summary, 'operations': list(self._summary['operations'])}

    def prerequisites(self, selectors):
        return {k:v for k,v in self._requires.items() if k in selectors and v in selectors
                and len(self._sites[k]) == len(self._sites[v]) == 1}

    def retry_links(self, selectors=None):
        """Limit check -> re-evaluated decision, only for unambiguous sites in the same loop."""
        required = self.prerequisites(self._sites if selectors is None else selectors)
        return {k:v for k,v in self._retries.items() if required.get(k) == v}

    def _site(self, selector):
        if not isinstance(selector, str) or not re.fullmatch(r'(?:trace:D[1-9]\d{0,3}|[^\W\d]\w{0,79}(?:@[1-9]\d{0,6})?)', selector):
            raise ValueError('Python 판단 위치 형식을 확인하세요.')
        matches = self._sites.get(selector, ())
        if len(matches) != 1 or not matches[0]:
            raise ValueError('Python 판단식과 분기의 연결을 하나로 확인할 수 없습니다.')
        return matches[0]

    def evidence(self, selector: str) -> tuple[int, str] | None:
        """Slice just the predicate at the verified site. Never copy a statement body or a comment."""
        _, expr = self._site(selector)
        if (not isinstance(expr, (ast.Name, ast.Compare, ast.BoolOp, ast.UnaryOp))
                or self._hints.get(expr, '') is None or expr.end_lineno - expr.lineno > 5
                or not public_values(expr)):
            return None
        # Unparsed expressions can include calls, subscripts and private arguments.
        # Keep a plain flag as source evidence only, not a proof of boolean equivalence.
        if not isinstance(expr, ast.Name):
            try:
                parse(ast.unparse(expr))
            except ValueError:
                # A logged branch may test flags or None. It is a source excerpt only;
                # this never expands the set of comparable predicates in find()/audit().
                if not self._case_only or not _simple_branch(expr):
                    return None
        # AST column offsets are UTF-8 bytes, even after Korean names. Index once per audit.
        if self._lines is None:
            self._lines = self._code.replace('\r\n', '\n').replace('\r', '\n').encode().split(b'\n')
        lines = self._lines[expr.lineno-1:expr.end_lineno]
        lines[-1] = lines[-1][:expr.end_col_offset]
        lines[0] = lines[0][expr.col_offset:]
        text = b'\n'.join(lines).decode()
        if len(text) > 512 or not re.fullmatch(r'''[\w \t\n()><=!+*'"-]+''', text):
            return None
        return expr.lineno, text

    def find(self, selector: str) -> tuple[int, str]:
        line, expr = self._site(selector)
        if not isinstance(expr, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
            raise ValueError('직접 비교하는 조건식이 필요합니다.')
        for i, node in enumerate(ast.walk(expr)):
            if i >= 160 or isinstance(node, (ast.NamedExpr, ast.Lambda, ast.IfExp, ast.comprehension)):
                raise ValueError('복합 Python 식은 별도 검토가 필요합니다.')
            if isinstance(node, ast.Constant) and isinstance(node.value, (bytes, str)) and len(node.value) > 128:
                raise ValueError('Python 조건값이 분석 범위를 넘었습니다.')
        text = ast.unparse(expr)
        if len(text) > 1024:
            raise ValueError('Python 조건식이 분석 범위를 넘었습니다.')
        return line, text


def _simple_branch(expr):
    for i, node in enumerate(ast.walk(expr)):
        if i >= 100 or not isinstance(node, (ast.Name, ast.Load, ast.Constant, ast.Compare, ast.cmpop,
                                            ast.BoolOp, ast.boolop, ast.UnaryOp, ast.Not)):
            return False
        if isinstance(node, ast.Constant) and node.value is not None and not (
                type(node.value) is int and abs(node.value) <= 10**10):
            return False
    return True


def comparison_shape(source):
    """Hash a whole program's syntax, hiding only numeric operands directly compared.

    This is a related-version hint, never file identity or proof of execution.
    """
    if not isinstance(source, str) or not 0 < len(source) <= 512 * 1024:
        return ''

    def mask(node):
        n = node.operand if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)) else node
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return ast.Name(id='$threshold', ctx=ast.Load())
        return node

    try:
        tree = ast.parse(source.removeprefix('\ufeff'))
        stack = [(tree, 0)]
        count = comparisons = 0
        while stack:
            node, depth = stack.pop()
            count += 1
            if count > 40000 or depth > 80:
                return ''
            if isinstance(node, ast.Compare):
                comparisons += 1
                node.left = mask(node.left)
                node.comparators = [mask(n) for n in node.comparators]
            stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
        return hashlib.sha256(ast.dump(tree).encode()).hexdigest() if comparisons else ''
    except (SyntaxError, ValueError, OverflowError, RecursionError, UnicodeError, MemoryError):
        return ''


def case_source(folder, decisions, *, metadata=None):
    """Read the explicitly chosen case directory only. Never run its scripts or follow links."""
    from work_catalog import no_links
    from work_evidence import _case_text

    if metadata is not None:
        metadata.pop('shape', None)
        metadata.pop('program', None)
    try:
        folder = Path(folder).absolute()
        if not folder.name or '..' in folder.parts or str(folder).startswith(('\\\\', '//')):
            return {}
        no_links(folder)
        program = None
        with os.scandir(folder) as entries:
            for i, entry in enumerate(entries):
                if i >= 512:
                    return {}
                if entry.name.lower().endswith('.py'):
                    if (program or not re.fullmatch(r'[\w][\w ().-]{0,94}\.py', entry.name, re.I)
                            or _PRIVATE.search(entry.name)
                            or re.search(r'password|secret|token|api[_ -]?key|cookie|비밀번호|인증키', entry.name, re.I)):
                        return {}
                    program = entry.name
        if not program:
            return {}
        source = _case_text(folder, program, 1024*1024)
        rules = PythonRules(source, case_only=True)
        results = {}
        for i, key in enumerate(decisions):
            if i >= 64:
                return {}
            if not isinstance(key, str) or not re.fullmatch(r'D[1-9]\d{0,3}', key):
                continue
            try:
                item = rules.evidence('trace:' + key)
            except ValueError:
                continue
            if item:
                line, text = item
                results[key] = dict(source_text=text, source_location=f'{program} {line}행')
        if results and metadata is not None:
            metadata.update(program=program, shape=comparison_shape(source))
        return results
    except (OSError, ValueError, TypeError, RecursionError):
        return {}
