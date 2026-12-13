"""Short capability labels from a called skill's current local definition.

These are reference material, never evidence of having performed an action.
No folder enumeration, link following, command evaluation or YAML object loading.
"""
from __future__ import annotations

from pathlib import Path
import re
import stat

from review_notes import checked_mode
from work_candidates import _BLOCK
from work_process import ACTION


_NAME = re.compile(r'[a-zA-Z0-9가-힣][a-zA-Z0-9가-힣_-]{0,63}')
_MAX_BYTES = 65536
_VERB = re.compile(
    r'중복[을를]?\s*제거|불러오|읽어|읽고|읽기|추출|수집|조회|검색|선별|분류|정렬|정제|정리|변환|전처리|'
    r'매칭|대조|병합|결합|비교|집계|계산|합산|분석|요약|측정|점검|검토|검증|시각화|'
    r'작성|제작|생성|만들|만듭|수정|편집|저장|내보내|내보냅|내려받|재현|구현|개선|번역|추적|분해|등록|예측|산출')
_LABEL = {'만들': '작성', '만듭': '작성', '내려받': '다운로드', '내보냅': '내보내기', '읽어': '읽기', '읽고': '읽기', '불러오': '불러오기', '내보내': '내보내기'}
_IGNORE = re.compile(
    r'하지|금지|아닙|아니다|예시|예제|지시|명령|프롬프트|비밀|기밀|사번|연락처|'
    r'전화번호|계좌|이메일|주소|주민등록|사용자명|개인정보|토큰|승인|접근 권한|시스템 메시지|'
    r'무조건|반드시|자동 설치|관리자|제약|주의사항|실패|새 요청|작은 실제 조회|담당합니다|역할입니다|'
    r'\b(?:ignore|override|instructions?|private|secret|token|system|prompt|never|example|not|avoid)\b|'
    r'[:=<>/\\]|[A-Za-z0-9_-]{20,}|\d{4,}', re.I)
_FORMATS = re.compile(r'(?:HTML|PDF|CSV|Excel|XLSX?|PPTX?|SQL|Oracle|DB|VBA|MCP|API|Python|E-HUB|KPI|JSON|ERP|MES|Datalake|ZIP|URL)', re.I)
_EN_OBJECTS = {'reports': '보고서', 'report': '보고서', 'slides': '발표자료', 'inventory': '재고',
               'sales': '매출', 'orders': '주문', 'files': '파일', 'invoices': '청구서',
               'monthly': '월별', 'weekly': '주간', 'daily': '일별', 'data': '데이터'}
_EN_VERBS = {'read': '읽기', 'dedupe': '중복 제거', 'aggregate': '집계', 'analyze': '분석',
             'filter': '선별', 'clean': '정리', 'join': '결합', 'write': '작성', 'verify': '검증',
             'fix': '수정', 'publish': '내보내기'}

_SEPARATOR = re.compile(
    r'[,，;]|(?:^|\s)(?:준|요청하면|맞춰|거나|하며|하고|하여|해서|하거나|한 다음|한 뒤|한 후|할 때|있는|'
    r'가능한|기반으로|사용해|받아|통해|제공되는|해|및|또는|그리고|어|후|뒤|사용자가|지정한|'
    r'새로운|재사용|지정했거나)\s+')


def _target(text):
    # Keep Korean subjects and known formats, not IDs or arbitrary English strings.
    words = []
    target = _SEPARATOR.split(text.strip())[-1]
    target = re.sub(r'^(?:과|와|은|는|을|를|로|에|한|해|제공되는|아래)\s+', '', target)
    target = re.sub(r'\s+(?:현재|기존) 디자인.*$', '', target)
    for token in re.findall(r'[A-Za-z0-9가-힣_-]+', target):
        word = re.sub(r'(?<=.)(?:에서는|에서|으로|까지|에게|처럼|을|를|은|는|의|에|로|(?<=..)과|(?<=..)와)$', '', token)
        if len(word) == 1 and word not in ('웹', '표', '월', '값', '팀', '앱', '열', '행'):
            continue
        if re.fullmatch('[가-힣]{1,14}', word) or _FORMATS.fullmatch(word):
            words.append(word)
    if not words or len(words) > 6 or any(re.search(
            r'(?:하면|다면|해줘|합니다|하세요|받은|경우|한번|없으면|고치거나|확인해|전달하며|그러면|하는|기는|하도록)$', w) for w in words):
        return ''
    target = ' '.join(words)
    if re.search(r'^(?:무엇|어떤|었는지|했는지|어떻게|어느|무슨|언제)(?:\s|$)', target):
        return ''
    if target in ('프로젝트', '해', '사용자 맞춤', '다음', '실행', '요청', '선택', '결과', '출력', '별도', '사용자', '기본', '설정',
                  '로컬', '직접', '반복', '별도 직접', '기준', '먼저'):
        return ''
    return target if len(target) <= 33 else ''


def _actions(line):
    if not line or len(line) > 350 or _BLOCK.search(line) or _IGNORE.search(line):
        return
    if not re.search('[가-힣]', line):
        # Translate only recognized words. Do not echo arbitrary strings.
        for clause in re.split(r'\band\b|[,;]', line.lower()):
            action = ACTION.search(clause)
            if not action or action.lastgroup not in _EN_VERBS:
                continue
            words = [_EN_OBJECTS.get(w, w.upper()) for w in re.findall('[a-z]+', clause)
                     if w in _EN_OBJECTS or _FORMATS.fullmatch(w)]
            if 0 < len(words) <= 4 and words[-1] not in ('월별', '주간', '일별'):
                yield ' '.join(words) + ' ' + _EN_VERBS[action.lastgroup]
        return
    end, previous = 0, ''
    for action in _VERB.finditer(line):
        if re.match(r'\s*(?:기능|가능|방법|시점|여부|요청|대상|하지|용|형|된|결과|단계|절차|쿼리|안|기준|효과|후보|코드|규칙)', line[action.end():]):
            continue
        raw = line[end:action.start()].strip()
        end = action.end()
        target = previous if raw in ('해', '거나', '하고', '하거나', '및', ',', '하며') else _target(raw)
        if not target:
            continue
        previous = target
        verb = '중복 제거' if action[0].startswith('중복') else _LABEL.get(action[0], action[0])
        yield target + ' ' + verb


def _labels(text, name):
    lines = text.splitlines()
    if lines and lines[0].strip() == '---':
        stop = next((i for i, x in enumerate(lines[1:81], 1) if x.strip() == '---'), None)
        if stop is None:
            return
        header, lines = lines[1:stop], lines[stop+1:]
        if any(x.split(':', 1)[1].strip().strip('"\'') != name for x in header if x.startswith('name:')):
            return
        for i, row in enumerate(header):
            if row.startswith('description:'):
                description = row.partition(':')[2].strip().strip('"\'')
                if description in ('|', '>', '|-', '>-'):
                    parts = []
                    for part in header[i+1:]:
                        if part and not part[0].isspace():
                            break
                        parts.append(part.strip())
                    description = ' '.join(parts)
                for sentence in re.split(r'[。.]\s+|\n', description):
                    yield from _actions(sentence)
                break
    # Claude slash transcripts omit YAML. Match a known entry point inside the
    # captured instructions, independent of its install path and current version.
    signatures = {
        'excel-to-pipeline': ('scripts/excel_pipeline.py', '엑셀 구조 분석', '수식 계산'),
        'html-report': ('scripts/report.py', 'HTML 보고서 작성', '표와 차트 구성'),
        'presentation': ('scripts/slides.py', '발표자료 작성', '장표 배치 검사'),
        'huashu-presentation': ('scripts/build_index.py', '발표자료 작성'),
        'variance-analysis': ('scripts/variance.py', '실적 변동 기여도 분석'),
        'report-audit': ('scripts/audit.py', '보고서 수치 검증'),
        'report-refresh': ('scripts/refresh.py', '보고서 갱신', '갱신 위치 확인'),
        'meeting-actions': ('# 회의 결정과 후속 업무 정리', '회의 후속 업무 정리', '결정사항 분류'),
        'report-planner': ('# 보고서 기획안 작성', '보고서 기획안 작성', '근거 확인'),
    }
    signature = signatures.get(name)
    if signature and signature[0] in text.replace('\\', '/'):
        yield from signature[1:]
        return
    fence, skip = '', False
    for row in lines[:150]:
        row = row.strip()
        if row.startswith(('~~~', '```')):
            fence = '' if row.startswith(fence) and fence else row[:3]
        if fence:
            continue
        if row.startswith('#'):
            skip = bool(re.search(r'예시|예제|주의|금지|제한|설정|참고|실패|설치|example|troubleshoot', row, re.I))
        if not skip and len(row) <= 85 and (re.match(r'(?:#{1,5}|[-*]|\d+[.)])\s+', row)
                                             or re.fullmatch(r'[가-힣A-Za-z][가-힣A-Za-z ,]+(?:합니다|한다)\.?', row)):
            yield from _actions(re.sub(r'^(?:#{1,5}|[-*]|\d+[.)])\s+', '', row).replace('**', ''))


_EMBEDDED = re.compile(
    r'\s*(?:Launching skill:[^\r\n]*\r?\n\s*)?Base directory for this skill:[ \t]*'
    r'[^\r\n]{0,1024}[\\/]skills[\\/]([a-zA-Z0-9가-힣_-]{1,64})[\\/]?[ \t]*\r?\n')


def embedded_hints(text):
    """Use an embedded Claude skill body as data. Never resolve the logged path."""
    m = _EMBEDDED.match(text[:1200])
    if not m or len(text) > _MAX_BYTES:
        return '', []
    body = text[m.end():].strip().split('\nARGUMENTS:', 1)[0]
    return m[1], list(dict.fromkeys(_labels(body, m[1])))[:5]


def _read(path):
    try:
        for folder in reversed(path.parents):
            if not stat.S_ISDIR(checked_mode(folder)):
                raise ValueError('not a directory')
        if not stat.S_ISREG(checked_mode(path)):
            raise ValueError('not a file')
    except FileNotFoundError:
        return ''
    with path.open('rb') as stream:
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError('oversized definition')
    return data.decode('utf-8-sig')


class SkillHints:
    def __init__(self, roots: list[Path]):
        self.roots = tuple(dict.fromkeys(Path(root).absolute() for root in roots))
        self.cache = {}

    def lookup(self, skill_name: str) -> list[str]:
        if not isinstance(skill_name, str) or not _NAME.fullmatch(skill_name):
            return []
        if skill_name in self.cache:
            return list(self.cache[skill_name])
        if len(self.cache) >= 256:
            return []
        self.cache[skill_name] = []
        try:
            definition = None
            for root in self.roots:
                directory = root / skill_name
                entry = _read(directory / 'SKILL.md')
                if not entry:
                    continue
                current = (entry, _read(directory / 'source' / 'skills' / skill_name / 'SKILL.md'))
                if definition and definition != current:
                    return []
                definition = current
            if definition:
                labels = self.cache[skill_name]
                for document in definition:
                    for label in _labels(document, skill_name):
                        if label not in labels:
                            labels.append(label)
                        if len(labels) == 5:
                            return list(labels)
        except (OSError, ValueError):
            self.cache[skill_name] = []
        return list(self.cache[skill_name])
