"""Reviewable procedure drafts. Only activity labels and references, never tool arguments."""
import re


# These are proposed controls. They are not events and cannot contribute to usage counts.
_CONTROLS = (
    ('기획안', '보고 대상, 필요한 결정과 근거 자료', '장별 결론을 수치와 연결하고 원인 가설을 분리합니다.',
     '결정할 사항과 근거가 부족한 항목을 검토자에게 전달합니다.'),
    ('회의|후속 업무', '회의 메모와 이전 회차 미결 목록', '제안과 확정 사항을 나누고 변경된 기한과 이월 건을 대조합니다.',
     '미지정 담당자와 기한은 빈칸으로 두고 회의 책임자에게 확인합니다.'),
    ('갱신|업데이트', '이전 보고서와 확정된 변경표', '변경 전 값과 대상 위치를 대조하고 원본 보존 여부를 확인합니다.',
     '대상 위치가 여럿이면 교체를 보류하고 변경표와 함께 검토를 요청합니다.'),
    ('수치 검증|수치 대조', '보고서와 지표별 원본 기준표', '단위, 기준일, 반올림과 누락된 지표를 확인합니다.',
     '불일치와 확인 불가를 분리해 작성자에게 돌려보냅니다.'),
    ('기여도|변동 분석', '두 기간의 실적과 같은 기준의 그룹 키', '그룹별 기여도 합계를 전체 증감과 대조하고 분모 변화를 확인합니다.',
     '합계 차이나 비교 불가 그룹은 별도로 표시하고 원인은 추가 근거로 확인합니다.'),
    ('보고서|시각화|발표자료|대시보드', '보고할 자료, 비교 범위와 독자', '표와 차트 수치를 원자료와 대조하고 제목, 단위와 빠진 항목을 확인합니다.',
     '결과물을 열어 본 뒤 근거가 부족한 결론은 검토 대상으로 남깁니다.'),
    ('수율|비율|불량률|합격률', '동일 범위의 분자와 분모, 집계 기준', '분모가 0인 항목을 분리하고 전체 비율을 합계로 다시 계산합니다.',
     '총계와 다른 수치가 있으면 해당 그룹의 분자와 분모를 함께 전달합니다.'),
    ('엑셀|수식', '원본 통합 문서와 대상 범위', '참조 오류와 미지원 수식을 구분하고 표본 계산을 원본과 대조합니다.',
     '미계산 항목을 남기고 계산에 영향을 받는 지표를 표시합니다.'),
    ('조회|집계|분석|비교', '데이터 출처, 대상 기간과 집계 단위', '필터, 중복, 누락과 집계 전후 건수를 대조합니다.',
     '조회 오류와 실제 0건을 구분하고 집계 범위와 함께 전달합니다.'),
    ('.', '해당 요청의 대상과 원본 자료', '원본과 산출물을 대조해 누락과 범위 변경을 확인합니다.',
     '확인되지 않은 사항을 표시하고 결과물과 함께 전달합니다.'),
)
_STATUS = {'result': '도구 응답 확인', 'error': '오류 발생', 'invoked': '호출만 확인',
           'mixed': '회차별 상태 확인 필요', 'requested': '요청만 확인'}


def propose(work, example):
    """Anchor each draft to a single task and order business stages, not CLI timestamps."""
    records = {a['label']: a for a in work['actions'] if a['basis'] != 'skill'}
    if not example or not records:
        return None
    actions = [records[key] for key in example if key in records]
    if not actions:
        return None

    def phase(a):
        # A receipt compares the already produced result. Keep that check after the operation.
        if a['label'] in ('변경 문구 대조', '기여도 합계 대조', '지표별 원본 대조'):
            return 3.5
        for i, words in enumerate(('조회|추출|구조 분석|읽기|수집', '정제|제거|선별|결합|집계|계산',
                                   '분석|비교|검토|검증|대조', '작성|제작|정리|갱신', '저장|내보내기')):
            if re.search('(' + words + ')$', a['label']):
                return i
        return 2

    steps, refs = [], []
    for action in sorted(actions, key=phase):
        status = _STATUS.get(action['status'], '확인 필요')
        if action.get('history'):
            status = ', '.join(f"{_STATUS[state]} {count}회" for state, count in sorted(action['history'].items()))
        if action['basis'] == 'skill_args' and action['status'] != 'error':
            status = '스킬에 요청한 내용'
        steps.append({'action': action['label'], 'status': status})
        refs.extend(action['evidence'][:1])
    topic = work['title'] + ' ' + ' '.join(example)
    _, inputs, check, handoff = next(c for c in _CONTROLS if re.search(c[0], topic))
    if any(a['status'] in ('error', 'mixed') for a in actions):
        handoff = '오류 또는 상태 차이가 있는 회차의 결과를 먼저 확인합니다. ' + handoff
    frequency = '단일 사례' if work['sessions'] == 1 else f"{work['sessions']}개 세션에 등장, 재시도 포함 가능"
    return {'objective': work['title'], 'trigger': f"해당 업무 요청 시 ({frequency})",
            'input': inputs, 'steps': steps, 'check': check, 'handoff': handoff,
            'evidence': list(dict.fromkeys(refs))[:5]}
