"""Reading copy for an already supported route. Never infer an outcome or a new edge."""
import re


def question(raw):
    """Phrase a small set of unambiguous tests as questions. Keep the source as a branch label."""
    text = ' '.join(raw.split())
    if text.endswith(('?', '？')):
        return text
    if text.endswith(' 때까지 반복'):
        text = text.removesuffix(' 때까지 반복')
        for suffix, ending in (('없을', '없나요?'), ('있을', '있나요?'), ('할', '했나요?'),
                               ('될', '됐나요?')):
            if text.endswith(suffix):
                return text[:-len(suffix)] + ending
        return raw
    for suffix, ending in (('있으면', '있나요?'), ('없으면', '없나요?'), ('하면', '하나요?'),
                           ('되면', '되나요?'), ('이면', '인가요?'), ('나면', '났나요?')):
        if text.endswith(suffix):
            return text[:-len(suffix)] + ending
    return raw


_ACTION = re.compile(
    r'(?:(.+) )?(조회|추출|검색|확인|검토|점검|검사|검증|대조|비교|계산|집계|분석|분류|증명|'
    r'정리|작성|제작|생성|변환|저장|갱신|정제|수정|요약|측정|판정|검수|처리|승인|확정|보류|표시|'
    r'재검사|재조회|재실행|재시도|재계산|재검증|반복|중단|종료|실행|수행|전달|요청|배정|산출)')


def _sentence(text):
    """Use Korean verb endings only on activity names, never edit quoted conditions or measurements."""
    if text == '반복 종료':
        return '반복을 마칩니다.'
    if text == '담당자 검토로 보류':
        return '담당자 검토가 필요해 처리를 보류합니다.'
    match = _ACTION.fullmatch(text)
    if not match:
        return text
    subject, verb = match.groups()
    if subject and re.fullmatch(r'[가-힣A-Za-z0-9 ]*[가-힣]', subject) and not subject.endswith(
            ('다시', '뒤', '후', '만', '로', '을', '를', '에', '에게', '하고', '계속', '반복', '직접', '즉시')):
        suffix = '을' if (ord(subject[-1]) - ord('가')) % 28 else '를'
        text = subject + suffix + ' ' + verb
    return text + '합니다.'


def case_summary(flow):
    """Summarize only recognized responses, never infer which prescribed path was taken."""
    records = [item['text'] for item in flow.get('knowledge', []) if item.get('label') == '실제 응답']
    if len(records) == 1:
        state = records[0].partition(' / ')[2]
        if state == '불일치 → 일치':
            return '처음에는 수치가 달랐지만 다시 대조했을 때는 일치했습니다.'
        if state == '불일치':
            return '수치가 일치하지 않았습니다. 이 기록만으로는 이후 조치를 확인할 수 없습니다.'
        if state == '일치':
            return '대조한 수치가 일치했습니다. 보고서 확정 여부는 별도입니다.'
        if state == '오류 → 응답 확인':
            return '오류 후 같은 작업을 다시 시도해 응답을 받았습니다. 결과의 정확성은 확인이 필요합니다.'
    if not records and any(d.get('basis') == '요청 조건' for d in flow.get('decisions', [])):
        return '요청한 조건을 정리했습니다. 실제로 어느 경로를 거쳤는지는 확인되지 않았습니다.'
    return ''


def prose_blocks(rows):
    """One block per visible node, in graph order. Labels and destinations come from the same edges."""
    blocks = []
    for row in rows:
        role = row['type']
        if role == 'exit':
            continue
        if role == 'path':
            # A request is a rule. A recorded event describes only the observed run.
            text = row['label']
            if not blocks[-1]['observed'] and row['to']:
                text = _sentence(text)
            blocks[-1]['paths'].append((row, text))
            continue
        observed = row.get('observed', False)
        title = row['label']
        if role == 'step' and not observed:
            title = _sentence(title)
        blocks.append(dict(row=row, title=title, observed=observed, paths=[]))
    return blocks
