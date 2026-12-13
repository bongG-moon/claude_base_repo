"""Preserve the association between a procedure, its source request and its knowledge."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_decisions import remember_route, representative_sop, build_routes


def policy(condition, definitions=()):
    return {'rules': [{'condition': condition, 'paths': [
        {'label': '해당', 'kind': 'next', 'action': '판정표 작성'}]}],
            'definitions': list(definitions)}


def render(row, notes=()):
    work = {'title': '불량률 계산', 'sessions': 2, 'actions': []}
    work['sop'] = representative_sop(work, row)
    return work['sop'], build_routes(work, row, notes, 'P01')


class ProcedureRoutes(unittest.TestCase):
    def test_same_rule_different_outcomes_do_not_share_status_or_refs(self):
        row = {'example': ['다른 요청']}
        for sid, state in [('S01', 'error'), ('S02', 'result')]:
            actions = {'불량률 계산': ('observed', state, sid + ':L3')}
            remember_route(row, actions, policy('불량률이 2% 이상이면'), [], {}, sid, sid + ':L1')
        sop, (first, other) = render(row)
        self.assertEqual(sop['steps'][0]['status'], first['steps'][0]['status'])
        self.assertEqual(first['steps'][0]['status'], '오류 발생')
        self.assertEqual(other['steps'][0]['status'], '도구 응답 확인')
        self.assertEqual(first['refs'], ['S01:L1', 'S01:L3'])
        self.assertEqual(other['refs'], ['S02:L1', 'S02:L3'])
        self.assertNotIn('S02:', str(sop))
        self.assertNotIn('S01:', str(other))

    def test_definition_scope_and_project_notes(self):
        row = {}
        actions = {'불량률 계산': ('request', 'requested', 'S01:L1')}
        rules = policy('불량률이 2% 이상이면', ('불량률은 불량 수를 검사 수로 나눈 값이다.', '재고는 실사 결과다.'))
        remember_route(row, actions, rules, [], {}, 'S01', 'S01:L1')
        note = dict(kind='personal-knowledge', projects=['P01'], text='불량률은 다른 기준이다.',
                    evidence=['S02:L2'], id='K01')
        _, (chart,) = render(row, [note])
        self.assertEqual([k['decision'] for k in chart['knowledge']], ['D1', ''])
        self.assertNotIn('다른 기준', str(chart))

    def test_path_after_truncated_stage_is_unknown(self):
        row = {}
        actions = {f'단계 {i}': ('request', 'requested', 'S01:L1') for i in range(23)}
        actions.update({'보고서 검증': ('request', 'requested', 'S01:L1'),
                        '보고서 작성': ('request', 'requested', 'S01:L1')})
        remember_route(row, actions, policy('일치하면'), [], {}, 'S01', 'S01:L1')
        _, (chart,) = render(row)
        gate, = chart['decisions']
        self.assertEqual(chart['omitted'], 1)
        self.assertEqual(gate['after'], 'S24')
        self.assertEqual([p['target'] for p in gate['paths']], ['', ''])

    def test_actual_error_is_not_a_threshold_result(self):
        row = {}
        actions = {'불량률 계산': ('observed', 'mixed', 'S01:L5')}
        calls = [dict(id='a', ordinal=1, status='error'), dict(id='b', ordinal=2, status='returned')]
        signals = {'a': (3, 'same', ['불량률 계산']), 'b': (5, 'same', ['불량률 계산'])}
        remember_route(row, actions, policy('불량률이 2% 이상이면'), calls, signals, 'S01', 'S01:L1')
        _, (chart,) = render(row)
        gate, observed = chart['decisions']
        self.assertEqual(gate['basis'], '요청 조건')
        self.assertEqual(observed['basis'], '같은 요청에서 관찰')
        self.assertEqual(chart['knowledge'][0]['decision'], observed['id'])
