from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_knowledge import _visible_lines, safe_text
from work_structure import build_flow


def document(ref, text, kind='markdown'):
    return {'id': ref, 'kind': kind, 'text': text}


def procedure(text, refs):
    return {'text': text, 'refs': refs, 'status': 'documented'}


def call(ref, line, *, tool='mcp__warehouse__query', status='returned'):
    return {'id': ref, 'kind': 'tool_call', 'locator': f'세션 12ab / JSONL {line}행 / 호출 {line}행',
            'tool': tool, 'status': status, 'text': '연결 도구 호출\n테이블: warehouse_receipts'}


def result(ref, line, call_line, *, tool='mcp__warehouse__query', status='returned'):
    return {'id': ref, 'kind': 'tool_result', 'locator': f'세션 12ab / JSONL {line}행 / 호출 {call_line}행의 응답',
            'tool': tool, 'status': status, 'text': ''}


def structure(sources, steps=()):
    return build_flow(sources, {'procedure': list(steps)}, safe_text, visible_lines=_visible_lines)


class WorkStructureTest(unittest.TestCase):
    def test_written_condition_anchors_to_its_step_and_both_explicit_alternatives(self):
        guide = document('guide', '# 작업 방법\n## 업무 절차\n1. LOT 번호 확인\n'
                         '2. LOT가 비면 검토 목록으로 보낸다. 그 외에는 정상 집계한다.\n3. 보고서 작성', 'skill')
        case = structure([guide, call('call', 8), result('reply', 9, 8)], (
            procedure('LOT 번호 확인', ['guide']), procedure('보고서 작성', ['guide'])))
        self.assertEqual([node['sequence'] for node in case['steps']], ['recorded', 'documented', 'documented'])
        self.assertIn('warehouse_receipts', case['steps'][0]['text'])
        condition, = case['branches']
        self.assertEqual(condition['after'], 'd1')
        self.assertEqual(condition['status'], 'documented')
        self.assertEqual(condition['condition'], 'LOT가 비면')
        self.assertEqual([(row['label'], row['action'], row['refs']) for row in condition['paths']],
                         [('조건 충족', '검토 목록으로 보낸다', ['guide']), ('그 외', '정상 집계한다', ['guide'])])
        self.assertTrue(all('target' not in row for row in condition['paths']))

    def test_recorded_error_and_repeated_same_tool_are_distinct_from_documented_one_path(self):
        evidence = [document('rule', '검사 수량이 없으면 처리 보류.', 'request'),
                    call('attempt', 2, status='error'), result('failure', 3, 2, status='error'),
                    call('retry', 4), result('reply', 5, 4)]
        case = structure(evidence)
        observed, documented = case['branches']
        self.assertEqual(observed['after'], 's1')
        self.assertEqual(observed['status'], 'observed')
        self.assertEqual(observed['paths'][0]['target'], 's2')
        self.assertEqual(observed['paths'][0]['refs'], ['attempt', 'failure', 'retry', 'reply'])
        self.assertEqual(documented['after'], '')
        self.assertEqual([row['label'] for row in documented['paths']], ['조건 충족'])

    def test_no_retry_edge_without_result_order_or_an_unambiguous_call_row(self):
        for evidence in ([call('a', 2, status='error'), call('b', 3), result('late', 4, 2, status='error')],
                         [call('a', 2, status='error'), call('b', 2), result('failure', 3, 2, status='error'), call('c', 5)],
                         [call('a', 2, status='error'), call('b', 4)],
                         [call('a', 2, status='error'), result('failure', 3, 2, status='error'),
                          call('edit', 4, tool='Write'), call('b', 5)]):
            with self.subTest(evidence=evidence):
                self.assertEqual(structure(evidence)['branches'], [])
        group = structure([call('a', 4), call('b', 4, tool='Read')])['steps']
        self.assertEqual(len(group), 1)
        self.assertEqual(group[0]['refs'], ['a', 'b'])

    def test_documented_tables_and_yes_no_lists_are_supported_without_model_narration(self):
        guide = document('guide', '### 판단 조건: 검사 결과가 유효한가?\n- 예: 집계에 포함\n- 아니오: 재검 요청\n'
                         '### 조건표\n| 판단 조건 | 해당 시 | 그 외 |\n| --- | --- | --- |\n'
                         '| 재처리 승인 완료 | 재집계 | 다음 날까지 보류 |\n'
                         '~~~text\n예외가 있으면 코드 명령 실행\n~~~')
        user = document('request', 'If the input list is incomplete then request missing values; otherwise approve the list.', 'request')
        narration = document('narration', '재고가 없으면 발주한다.', 'assistant')
        case = structure([guide, user, narration])
        self.assertEqual([row['condition'] for row in case['branches']],
                         ['검사 결과가 유효한가?', '재처리 승인 완료', 'the input list is incomplete'])
        self.assertTrue(all(len(row['paths']) == 2 for row in case['branches']))
        self.assertEqual(case['branches'][2]['paths'][1]['action'], 'approve the list')

    def test_named_decision_collects_listed_outcomes_without_assuming_rejoin(self):
        guide = document('guide', '### 판단 조건: 이상 발생 범위\n'
                         '- 단일 설비에서 발생 → 설비 편차 확인\n'
                         '- 여러 설비에서 발생 → 자재 LOT와 공정 조건 비교\n'
                         '## 보고서\n- 비교표 → 보고서 작성')
        decision, = structure([guide])['branches']
        self.assertEqual(decision['condition'], '이상 발생 범위')
        self.assertEqual([(row['label'], row['action']) for row in decision['paths']],
                         [('단일 설비에서 발생', '설비 편차 확인'), ('여러 설비에서 발생', '자재 LOT와 공정 조건 비교')])
        self.assertTrue(all('target' not in row for row in decision['paths']))


if __name__ == '__main__':
    unittest.main()
