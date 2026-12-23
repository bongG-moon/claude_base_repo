"""Presentation-only grouping for an already collected, anonymized account map."""
import re

from work_actions import _DEFAULT, _VERBS, is_tool_step
from work_candidates import _BLOCK


# A lookup followed by more lookups or checks is still a single inspection.
_INSPECTION = set('읽기 조회 검색 탐색 조사 확인 점검 검토 검증 검사 비교 대조 테스트'.split())
_OPERATIONS = (_INSPECTION | _VERBS | {v.split()[-1] for v in _DEFAULT.values()}
               | set('보완 구분 구성 생성 제작 내보내기 승인 보류 처리 전달'.split()))


def _has_process(work):
    """A reviewed group may contain separate attempts. Never splice their steps."""
    if work.get('name_source') == 'uncertain':
        return False
    charts = work.get('flows') or []
    if not charts:
        # Older maps may have a draft without a diagram.
        steps = (work.get('sop') or {}).get('steps', [])
        charts = [{'steps': [{'label': step.get('action')} for step in steps]}]
    for chart in charts:
        verbs = {s['label'].split()[-1] for s in chart.get('steps', []) if (s.get('label') or '').strip()}
        if verbs and work.get('name_source') == 'model' and work.get('group_size', 1) > 1:
            return True
        if verbs and chart.get('decisions'):
            return True
        verbs &= _OPERATIONS
        if len(verbs) >= 2 and verbs - _INSPECTION:
            return True
    return False


def _title(work):
    """Use only a normalized work title. Paths, tool names and notes are never title sources."""
    if work.get('has_assignment') is False or work.get('name_source') == 'uncertain':
        return ''
    if 'has_assignment' not in work:
        # Older exports lack request-level filtering of catalog analysis and helper operations.
        if work.get('purpose') in ('기준 관리', '분류 보류', '업무 분석과 기준 검토'):
            return ''
        actions = work.get('actions', [])
        if actions and all(a.get('basis') == 'skill' or a.get('status') == 'possible'
                           or (a.get('basis') == 'observed' and is_tool_step(a.get('label', '')))
                           for a in actions):
            return ''
    title = ' '.join((work.get('title') or '').split())
    if (title in ('미분류', '업무 미분류', '업무 대상 미확인', '업무 목적 미확인', '선호와 업무 기준', '개인 선호 확인', '업무 기준 확인')
            or title.endswith('(추정)') or _BLOCK.search(title)
            or not re.fullmatch(r'[가-힣A-Za-z0-9 _&+()-]{1,120}', title)):
        return ''
    return title


def _short(text, limit):
    if len(text) <= limit:
        return text
    return (text[:limit+1].rpartition(' ')[0] or text[:limit]).rstrip(',') + '…'


def _topic(title):
    first = title.partition(' 및 ')[0]
    subject, _, verb = first.rpartition(' ')
    if not subject or (verb not in _OPERATIONS and first != title):
        subject = first
    if len(subject.split()) >= 3:
        subject = re.sub(r' (?:(?:일일|일간|주간|월간|분기|연간|HTML|PPT) )?보고서$', '', subject)
    return _short(subject, 14)


def _heading(pid, titles):
    # The map already ranks work groups. Keep that ranking without implying a sequence.
    topic = '기타 기록'
    description = '업무 절차를 구분하기 어려운 기록을 한데 모았습니다.'
    if titles:
        topic = _topic(titles[0])
        if any(_topic(title) != topic for title in titles[1:]):
            topic += ' 등'
        description = _short(', '.join(titles[:3]) + (' 등' if len(titles) > 3 else ''), 64)
        if description == topic:
            description += ' 관련 기록'
    if pid == 'P00':
        topic = '작업 위치 미확인 또는 혼합'
    elif not re.fullmatch(r'P[0-9]+', str(pid)):
        pid = '식별자 미확인'
    return f'{pid}({topic})', description


def project_summary(project):
    """Partition original works exactly once, preserving every detail and link target."""
    processes, other, titles, single = [], [], [], []
    for work in project.get('works', []):
        title = _title(work)
        if title and _has_process(work):
            processes.append(work)
            titles.append(title)
        else:
            other.append(work)
            if title:
                single.append(title)
    pid = project['id']
    named = list(dict.fromkeys(title for w in (processes or other)
                               if w.get('name_source') == 'model' and (title := _title(w))))
    if named and pid != 'P00' and re.fullmatch(r'P[0-9]+', str(pid)):
        # The model already supplied concise business names. Keep a complete name
        # in the heading and never repeat it or fragments of requests beside it.
        label = f'{pid}({named[0]})'
        description = '다른 업무 / ' + named[1] if len(named) > 1 else ''
    else:
        label, description = _heading(pid, titles or single)
    return dict(label=label, description=description, processes=processes, other=other)
