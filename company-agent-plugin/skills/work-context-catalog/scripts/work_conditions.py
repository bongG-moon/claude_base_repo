"""Only explicit, bounded rules. Callers must validate user provenance and
retain the source ID. These are intentions, never proof a branch ran.
"""
import re
import unicodedata

from work_candidates import _BLOCK


# These are safe request phrases, not long-term preference candidates.
_REQUEST_VERBS = re.compile(r'(?:다시\s*|재|반복\s*)실행해|확인해\s*줘|알려\s*줘|'
                            r'(검증 명령은 [a-z_]{1,24}\.py로 )실행해(?=줘)')
_NEGATIVE_CONDITION = re.compile(r'(?:일치|통과|승인|충족)하지\s+않으면')
_EXCLUDE = re.compile(
    r'하지\s*(?:마|말|않)|지\s*(?:말[고아]|마세요|마\b)|금지|안\s*(?:해|하)|말아|'
    r'가정|예시|예를|예컨대|가령|설명|뜻이|가능할|가능한가|인용|회의록|발언|라고\s*|'
    r'전송|삭제|제거|외부|공유|게시|다운로드|업로드|설치|메일|로그인|인증|기밀|'
    r'이름|성명|사번|전화|연락처|주소|계좌|고객명|[가-힣]{2,4}\s*(?:님|대리|과장|부장|선임|팀장)|'
    r'[‘’“”「」『』《》\x27\[\]#]|\b(?:sample|discuss|describe|suppose|imagine|not|never|PII|name|email)\b', re.I)
_REQUEST = re.compile(r'(?:줘|주세요|주십시오|부탁해|부탁드립니다|해라|하라|할 것|해|하세요|바랍니다)$')
_SENTENCE = re.compile(r'[.。!]+(?=\s|$)|[;\n]+')
_KEEP = re.compile(r'기준표(?:는|를) 변경하지 말고 (?:결과는 )?요약만 알려줘')
_REVIEW = re.compile(r'(?:실제 )?전송은 하지 않고 (담당자 검토 대상으로만 표시)해(?:줘)?')
_OTHER = r'아니면|그렇지\s*않으면|그\s*외(?:에는|의 경우)?|otherwise\b|else\b'
_AMOUNT = r'[+\-−]?(?:\d{1,3},\d{3}|\d{1,6})(?:\.\d{1,5})?\s*(?:%[pP]?|퍼센트|시간|초|분|원|건|회|번|개|행|명|점|일|MB|GB|ppm)?'
_THRESHOLD = rf'(?:(?:>=|<=|==|!=|>|<|=|≤|≥|≠)\s*)?{_AMOUNT}\s*(?:이상|이하|초과|미만)?'
_SUBJECT = (
    r'(?:(?:공정별|원본|조회|집계|검사|검증|비교|대조|결과|수치|보고서|작업|실적|합계|재시도|오류|승인|누락|불량|중복)\s*)?'
    r'(?:차이|오차|편차|차액|변동률|증감률|수율|불량률|합격률|납기율|출고율|재고|건수|수량|생산량|출고량|수치|합계|값|결과|'
    r'자료|데이터|대상|항목|누락|중복|오류|에러|실패|불일치|이상|문제|승인|조건|기준|목표|한도|제한|횟수|재시도|검증|조회|UPH|TAT)'
    r'(?:이|가|은|는|을|를)?\s*')
_STATE = (
    r'(?:(?:다시|계속|아직|모두|전부|그래도|기준을)\s*)?(?:일치|불일치|통과|발생|수렴|완료|해결|해소|실패|초과|미달|충족|정상|성공|승인|'
    r'거절|반려|누락|오류|에러|중복|발견|확인|종료|미승인|유효|부족|도달|만족|존재)(?:이|하|되|인|한|할|된|될|하는|되는)?'
    r'|있(?:는|을)?|없(?:는|을)?|나(?:는|올|오)?|남(?:는|을|아 있)?|비어 있(?:는|을)?|같(?:은|을)?|다르|다른')
_END = r'(?:이?라면|이?면|으면|인?\s*경우(?:에는|에|는)?|(?:[할일]|[이가]\s+될)?\s*때까지|\s+시)'
_OPPOSITE = {'이상': '미만', '미만': '이상', '이하': '초과', '초과': '이하'}
_BOUND = re.compile(rf'(?P<subject>{_SUBJECT})?(?P<amount>{_AMOUNT})?\s*(?P<op>이상|이하|미만|초과)(?:이?면|\s+시)')
_EN = (r'if\s+(?:error|failure|missing data|mismatch|approved|rejected|'
       rf'(?:defect rate|yield|count|difference)\s*(?:>=|<=|==|!=|>|<|=)\s*{_AMOUNT})')
_TRIGGER = re.compile(
    rf'(?<!\w)(?:(?P<other>{_OTHER})|(?P<en>{_EN})|'
    r'(?P<cap>최대\s*[1-9]\d{0,2}\s*(?:회|번))\s*(?P<overflow>초과(?:하면|\s+시))|'
    r'(?P<short>(?:이상|이하|미만)(?:이?면|\s+시))|'
    rf'(?P<ko>(?:{_SUBJECT})?(?:{_NEGATIVE_CONDITION.pattern}|(?:(?:{_THRESHOLD})(?:\s+실패하)?|(?:{_STATE})){_END})))'
    rf'(?=$|[\s,，:：→])', re.I)
_LIMIT = re.compile(r'(?<!\w)(?:최대\s*)?[1-9]\d{0,2}\s*(?:회|번)(?:까지만|까지|만)?(?=$|[\s,])')
# No arbitrary targets, IDs, contact details, filenames or code can be output.
_OBJECT = (
    r'(?:원본|원자료|원시|보고서|수치|수량|오류|에러|자료|파일|결과|대상|항목|처리|데이터|목록|표|계획|실적|검사|'
    r'제품|공정|생산|출고|주간|일일|월간|정상|비정상|누락|승인|미승인|내용|내역|오차|차이|검토|확인|재검사|재검토|'
    r'담당자|관리자|검토자|책임자|승인자|사용자|원인|기준|조건|이유|횟수|작업|절차|단계|이전|다음|해당|이상|'
    r'다른|최종|수정|조치|경고|예외|상태|요약|초안|재시도|검증|합계|출고량|출하|저장|생성|불량|CSV|PDF|HTML|PPT)'
    r'(?:을|를|가|이|로|으로|에|의|은|는|에게|한테|에서|만|까지|부터|도|과|와)?')
_VERB = (
    r'(?:재)?(?:검사|조회|시도|실행|검토|점검|확인|처리|검증|계산|비교|대조|분석|집계|요청|분류|배정|측정|작성|제출|시작|수정|'
    r'생성|출고|출하|갱신|보고|반복|통과|승인|보류|반려|전달|문의|종료|중지|중단|정지|완료|확정|진행|유지|저장|기록|'
    r'전환|검수|표시|정리|이관|보완|교체|제외|추가|추출|발행|대기|경고|알림|요약|변환|수집|수신|재개)')
_VERB_FORM = re.compile(rf'{_VERB}(?:한|후|하고|해서|하며|하되|를|을|해|해주고)?')
_WORD = re.compile(rf'{_OBJECT}|정상적으로|다시|계속|먼저|즉시|후|뒤|후에|다음에|그리고|다시한번|반드시|한번|'
                   r'한|번|더|그대로|만|끝|직접|자동으로|뒤에|바로', re.I)
_EN_ACTION = re.compile(r'(?:retry|recheck|repeat|stop|hold|request review|escalate|approve|release|continue)', re.I)
_ENDING = re.compile(r'(?:해\s*(?:줘|주세요|주십시오|주고)|해라|하라|하세요|하고|해|하되|할 것)$')
_PREFIX = re.compile(r'(?:하고|해주고|한 뒤|한 후|한 다음|해서|하여|하되|하고서|해 줘|해줘|주세요|해|[,，])$')


def _action(text, loop):
    text = text.strip(' ,，:：→')
    text = re.sub(r'^(?:then\s+|그리고\s+)', '', text, flags=re.I)
    limits = list(_LIMIT.finditer(text))
    if len(limits) > 1:
        return None
    limit = ''
    if limits:
        match = limits[0]
        limit = re.sub(r'(?:까지만|까지|만)$', '', match[0])
        text = (text[:match.start()] + ' ' + text[match.end():]).strip()
    text = ' '.join(_ENDING.sub('', text).split())
    if not 1 <= len(text) <= 74:
        return None
    if not _EN_ACTION.fullmatch(text):
        words = text.split()
        if not _VERB_FORM.fullmatch(words[-1]) or any(not (_VERB_FORM.fullmatch(w) or _WORD.fullmatch(w)) for w in words[:-1]):
            return None
    if loop or re.search('반복|repeat', text, re.I):
        kind = 'repeat'
    elif re.search(r'중지|중단|정지|종료|보류|반려|stop|hold', text, re.I):
        kind = 'stop'
    elif re.search(r'다시|재시도|재조회|재검사|재실행|재검증|재계산|retry|recheck', text, re.I):
        kind = 'retry'
    elif re.search(r'검토|담당자|책임자|승인자|관리자|승인 요청|문의|review|escalate', text, re.I):
        kind = 'review'
    else:
        kind = 'next'
    return {'action': text, 'kind': kind}, limit


def _complement(first, second):
    """Expand only an adjacent, exactly complementary threshold on the same metric."""
    left, right = _BOUND.fullmatch(first), _BOUND.fullmatch(second)
    if not left or not right or not left['subject'] or not left['amount'] or _OPPOSITE[left['op']] != right['op']:
        return ''
    if any(right[k] and right[k].replace(' ', '') != left[k].replace(' ', '') for k in ('subject', 'amount')):
        return ''
    if right['subject']:
        return second
    subject = left['subject'].rstrip()
    return f'{subject} {second}' if right['amount'] else f"{subject} {left['amount'].rstrip()} {second}"


def _context_only(sentence):
    if (_KEEP.fullmatch(sentence) or re.match(r'^(?:검증|실행|테스트) 명령(?:어)?[은는] ', sentence)
            or re.fullmatch(r'(?:결과는 )?요약만 (?:답해|알려)줘|(?:기준표|원본|원자료)[은는] 보존해줘', sentence)):
        return True
    if _REQUEST.search(sentence) or re.search(r'정의|뜻하|의미|계산식|산식|분모|분자', sentence):
        return False
    return bool(re.search(r'\.(?:md|csv|html|xlsx|txt|docx|pptx)(?![a-z0-9])|(?:수정|변경)해도 (?:돼|됩니다)$|'
                          r'\d+\s*(?:개|건|점|행|명|원|%)', sentence, re.I))


def parse_request(text):
    if not isinstance(text, str) or not (4 <= len(text) <= 1200) or text.count('\n') > 8:
        return [], text
    normalized = unicodedata.normalize('NFKC', text.strip())
    if not re.search(r'면|경우|때까지|시\s|\bif\b', normalized, re.I):
        return [], text
    if _BLOCK.search(_REQUEST_VERBS.sub(r'\1', normalized)):
        return [], text
    sentences = [s for part in _SENTENCE.split(normalized) if (s := ' '.join(part.split()))]
    if not any(_REQUEST.search(s) or s.lower().startswith('if ') for s in sentences):
        return [], text
    rules, main = [], []
    prior = review_only = False
    for sentence in sentences:
        # A non-delivery qualifier takes precedence over a preceding handoff.
        if match := _REVIEW.fullmatch(sentence):
            review_only = match[1]
            continue
        if _EXCLUDE.search(_NEGATIVE_CONDITION.sub('', sentence)) and not _KEEP.fullmatch(sentence):
            return [], text
        triggers = list(_TRIGGER.finditer(sentence))
        if not triggers:
            # Data examples and file/command instructions are not business operations.
            if not _context_only(sentence):
                main.append(sentence)
            prior = False
            continue
        prefix = sentence[:triggers[0].start()].strip()
        if prefix and not _PREFIX.search(prefix):
            return [], text
        if prefix:
            main.append(prefix.rstrip(',，'))
        for i, hit in enumerate(triggers):
            end = triggers[i+1].start() if i+1 < len(triggers) else len(sentence)
            cond = hit[0]
            if len(cond) > 70:
                return [], text
            parsed = _action(sentence[hit.end():end], cond.endswith('때까지'))
            if not parsed:
                return [], text
            path, limit = parsed
            adjacent = rules and len(rules[-1]['paths']) == 1 and (i or (prior and not prefix))
            paired = _complement(rules[-1]['condition'], cond) if i and adjacent and not limit else ''
            if paired:
                rules[-1]['paths'][0]['label'] = rules[-1]['condition']
                rules[-1]['paths'].append(dict(label=paired, **path))
            elif hit['short']:
                return [], text
            elif hit['cap']:
                if (not adjacent or limit or rules[-1].get('limit')
                        or rules[-1]['paths'][0]['kind'] not in ('repeat', 'retry')):
                    return [], text
                rules[-1]['limit'] = hit['cap']
                rules[-1]['paths'].append(dict(label=hit['overflow'], **path))
            elif hit['other']:
                if not rules or len(rules[-1]['paths']) != 1 or (not i and (not prior or prefix)) or limit:
                    return [], text
                rules[-1]['paths'].append(dict(label=cond, **path))
            elif (cond in ('초과하면', '초과 시') and rules and rules[-1].get('limit')
                  and (i or (prior and not prefix)) and not limit and len(rules[-1]['paths']) == 1):
                rules[-1]['paths'].append(dict(label=cond, **path))
            else:
                rule = {'condition': cond, 'paths': [dict(label='해당', **path)]}
                if limit:
                    rule['limit'] = limit
                rules.append(rule)
        prior = True
    if not rules or len(rules) > 6:
        return [], text
    if review_only:
        for rule in rules:
            for path in rule['paths']:
                if '전달' in path['action']:
                    if path['action'] != '담당자에게 전달':
                        return [], text
                    path.update(action=review_only, kind='review')
    return rules, '. '.join(main)


def extract_rules(text):
    """Extract bounded, explicitly stated request branches, never assumed outcomes."""
    return parse_request(text)[0]


def task_text(text):
    """Remove only safely parsed branches for the downstream activity parser."""
    return parse_request(text)[1]
