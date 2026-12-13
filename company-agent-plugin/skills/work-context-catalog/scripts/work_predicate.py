"""Compare bounded scalar predicates, without evaluating untrusted Python or Excel."""
import ast
from itertools import islice, product
import operator
import re

# Only scalar comparisons, numeric arithmetic and logical operators are supported.
_OP = {ast.Gt: ('>', operator.gt), ast.GtE: ('>=', operator.ge), ast.Eq: ('==', operator.eq),
       ast.NotEq: ('!=', operator.ne), ast.Add: ('+', operator.add), ast.Sub: ('-', operator.sub),
       ast.Mult: ('*', operator.mul)}
_FUN = {name: fn for name, fn in _OP.values()}
_BAD = re.compile(r'__|password|secret|token|api_?key|passwd|cookie|인증키|비밀번호|사번', re.I)
_IDENT = re.compile(r'[A-Za-z가-힣][A-Za-z0-9_가-힣]{0,31}')


def identifier(value):
    return isinstance(value, str) and _IDENT.fullmatch(value) and not _BAD.search(value)


def _node(n):
    if isinstance(n, ast.Name) and identifier(n.id):
        return ('var', n.id)
    if isinstance(n, ast.Constant):
        if type(n.value) is int and abs(n.value) <= 10**10:
            return ('num', n.value)
        if type(n.value) is str and re.fullmatch(r'[\w -]{1,12}', n.value) and not _BAD.search(n.value):
            return ('str', n.value)
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
        sub = _node(n.operand)
        if sub[0] == 'num':
            return ('num', -sub[1])
    if isinstance(n, ast.BoolOp):
        op = 'and' if isinstance(n.op, ast.And) else 'or'
        children = []
        for child in n.values:
            node = _node(child)
            if node[0] not in ('and', 'or', '>', '>=', '==', '!=', 'not'):
                raise ValueError
            children.extend(node[1:] if node[0] == op else [node])
        return (op, *sorted(children))
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        return ('not', _node(n.operand))
    if isinstance(n, ast.Compare) and len(n.ops) == 1:
        left, right, op = _node(n.left), _node(n.comparators[0]), type(n.ops[0])
        if op in (ast.Lt, ast.LtE):
            left, right = right, left
            op = ast.Gt if op is ast.Lt else ast.GtE
        if op in (ast.Eq, ast.NotEq) and left > right:
            left, right = right, left
        if op in _OP:
            return (_OP[op][0], left, right)
    if isinstance(n, ast.BinOp) and type(n.op) in _OP:
        return (_OP[type(n.op)][0], _node(n.left), _node(n.right))
    raise ValueError


def parse(text, *, request=False):
    if not isinstance(text, str) or not 1 <= len(text) <= 384 or any(x in text for x in '#\r\n\\'):
        raise ValueError
    if request:
        text = text.replace('≥', '>=').replace('≤', '<=').replace('×', '*').replace('≠', '!=')
        text = re.sub(r'\s+이면서\s+', ' and ', text)
        text = re.sub(r'\s+또는\s+', ' or ', text)
        text = re.sub(r'(?<![><!=])=(?!=)', '==', text)
    try:
        root = ast.parse(text.strip(), mode='eval').body
        if sum(1 for _ in ast.walk(root)) > 100 or not isinstance(root, (ast.BoolOp, ast.Compare, ast.UnaryOp)):
            raise ValueError
        norm = _node(root)
        if norm[0] == 'num' or not any(isinstance(n, ast.Name) for n in ast.walk(root)):
            raise ValueError
        return norm, ast.unparse(root)
    except (SyntaxError, RecursionError, OverflowError):
        raise ValueError from None


def _value(n, env, fold=False):
    kind = n[0]
    if kind == 'var':
        return env[n[1]]
    if kind in ('str', 'num'):
        return n[1]
    if kind == 'and':
        return all(_value(c, env, fold) for c in n[1:])
    if kind == 'or':
        return any(_value(c, env, fold) for c in n[1:])
    if kind == 'not':
        return not _value(n[1], env, fold)
    a, b = _value(n[1], env, fold), _value(n[2], env, fold)
    if type(a) is not type(b) or (type(a) is not int and kind not in ('==', '!=')):
        raise ValueError
    if fold and type(a) is str:
        a, b = a.casefold(), b.casefold()
    result = _FUN[kind](a, b)
    if type(result) is int and abs(result) > 2**53 - 1:
        raise ValueError
    return result


def changed(expected, actual, values, when=None, *, excel=False):
    """Return None for unsupported inputs. Never substitute 0 for missing values."""
    try:
        if when and not _value(when, values, excel):
            return None
        return _value(expected, values, excel) != _value(actual, values, excel)
    except (KeyError, ValueError):
        return None


def compare(expected, actual, *, excel=False):
    """A syntactically different but unproven predicate is never a confirmed mismatch."""
    if actual == expected:
        return 'match', ''
    domains = {}
    def scan(n):
        if n[0] == 'var':
            domains.setdefault(n[1], {})
        elif n[0] not in ('num', 'str'):
            for child in n[1:]:
                scan(child)
            if n[0] in ('>', '>=', '==', '!='):
                for v, k in ((n[1], n[2]), (n[2], n[1])):
                    if v[0] == 'var' and k[0] in ('str', 'num'):
                        adjacent = (k[1], 'OTHER') if k[0] == 'str' else (k[1], k[1]+1, k[1]-1)
                        domains[v[1]].update(dict.fromkeys(adjacent))
    scan(expected)
    scan(actual)
    if len(domains) <= 8:
        for domain in domains.values():
            if not any(type(k) is str for k in domain):
                domain.update(dict.fromkeys((0, 1, 2, 100, 10000)))
        for row in islice(product(*domains.values()), 2048):
            env = dict(zip(domains, row))
            try:
                a, b = _value(expected, env, excel), _value(actual, env, excel)
            except ValueError:
                continue
            if a != b:
                example = ', '.join(f'{k}={v}' for k, v in env.items())
                return 'different', example + (' → 요청 참, 구현 거짓' if a else ' → 요청 거짓, 구현 참')
    return 'unknown', '표현은 다르지만 서로 다른 결과를 내는 조건을 확인하지 못했습니다.'
