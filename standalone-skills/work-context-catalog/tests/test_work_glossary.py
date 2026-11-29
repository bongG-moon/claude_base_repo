import json
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_glossary import build_domain
from work_knowledge import safe_text


def source(sid, kind, text, **meta):
    return {'id': sid, 'kind': kind, 'text': text, **meta}


class WorkGlossaryTest(unittest.TestCase):
    def test_explicit_definitions_and_schema_observations_have_distinct_provenance(self):
        result = build_domain([
            source('guide', 'skill', '## 업무 용어\n| 용어 | 정의 |\n| --- | --- |\n'
                   '| `lot_id` | 동일 생산 묶음의 ID |\n| Hold | 검사 결과 확인 중 |\n'
                   '### 재검\n검사 판정을 다시 확인하는 과정\n## 요청 예시\n상태: 승인 여부'),
            source('request', 'request', 'LOT란 같은 조건으로 생산한 자재 묶음이다. '
                   'LOT가 비면 집계에서 제외하고 검토 목록에 남겨줘. WIP stands for Work in Process.'),
            source('tool', 'tool_result', '결과 컬럼: lot_id, confirmed_qty, receipt_status\n'
                   'MCP 입력 이름: sql_query, retry_mode\n반환 행 수: 15', status='returned'),
        ], {}, safe_text)
        index = {row['term']: row for row in result['terms']}
        self.assertEqual(index['lot_id'], {'term': 'lot_id', 'meaning': '동일 생산 묶음의 ID', 'refs': ['guide'], 'status': 'documented'})
        self.assertEqual(index['confirmed_qty'], {'term': 'confirmed_qty', 'meaning': '', 'refs': ['tool'], 'status': 'observed'})
        self.assertEqual(index['LOT']['refs'], ['request'])
        self.assertEqual(index['재검']['meaning'], '검사 판정을 다시 확인하는 과정')
        self.assertEqual(index['WIP']['meaning'].rstrip('.'), 'Work in Process')
        self.assertNotIn('상태', index)
        self.assertNotIn('retry_mode', index)
        exception = next(row for row in result['rules'] if row['kind'] == 'exception')
        self.assertIn('검토 목록', exception['text'])
        self.assertEqual(exception['refs'], ['request'])

    def test_conflicting_meanings_stay_separate_and_duplicate_evidence_merges(self):
        result = build_domain([
            source('a', 'request', 'LOT란 자재 생산 묶음입니다.'),
            source('b', 'markdown', 'LOT: 자재 생산 묶음입니다'),
            source('c', 'skill', 'LOT란 출하 건을 분류하는 단위입니다.'),
        ], {}, safe_text)
        self.assertEqual(len(result['terms']), 2)
        self.assertTrue(all(row['conflict'] for row in result['terms']))
        self.assertEqual([row['refs'] for row in result['terms']], [['a', 'b'], ['c']])

    def test_rules_use_documented_context_and_exclude_secret_or_invented_data(self):
        result = build_domain([
            source('md', 'markdown', '---\nexample_id: do-not-use\n---\n## 용어\n'
                   '```text\nLOT: 가상의 값\n```\nAPI_KEY: internal-unmasked-credential\n'
                   '확인자: user@example.com\n'
                   '## 검증 기준\n수량 합계가 원본과 일치할 때만 제출한다.\n'
                   '## 집계 기준\n| 조건 | 조치 |\n| --- | --- |\n| 상태가 확정일 때 | 총수량에 합산한다 |\n'
                   '## 데이터 보정 규칙\n현지 생산일 기준으로 입력값을 보정한다.'),
            source('failed', 'tool_result', '필요 데이터: fictitious_column', status='error'),
            source('assistant', 'assistant', 'LOT란 추측한 정의다. 수량 합계가 원본과 일치할 때만 제출한다.'),
        ], {'constraints': [{'text': '수량을 대기 상태에서 합산하지 않는 예외 후보', 'refs': ['md'], 'status': 'proposed'}]}, safe_text)
        serialized = json.dumps(result, ensure_ascii=False)
        for hidden in ('가상의 값', 'internal-unmasked-credential', 'user@example.com', 'fictitious_column', '추측한 정의'):
            self.assertNotIn(hidden, serialized)
        self.assertEqual(result['terms'], [])
        self.assertTrue(any(row['kind'] == 'validation' and row['refs'] == ['md'] for row in result['rules']))
        self.assertTrue(any(row['kind'] == 'decision' and '확정일 때 →' in row['text'] for row in result['rules']))
        self.assertTrue(any(row['kind'] == 'data' and '현지 생산일' in row['text'] for row in result['rules']))
        self.assertTrue(any(row['status'] == 'proposed' and row['refs'] == ['md'] for row in result['rules']))

    def test_output_names_do_not_establish_exception_handling(self):
        result = build_domain([
            source('report', 'markdown', '## 산출물\n'
                   'LOT별 확정 수량과 대기 수량 비교표, LOT 누락 건의 검토 목록\n'
                   'LOT 누락으로 보류된 주문 목록'),
            source('request', 'request', 'LOT 번호가 없으면 검토 목록에 별도로 남긴다.'),
        ], {}, safe_text)
        self.assertEqual(result['rules'], [{
            'kind': 'exception', 'text': 'LOT 번호가 없으면 검토 목록에 별도로 남긴다.',
            'refs': ['request'], 'status': 'documented',
        }])


if __name__ == '__main__':
    unittest.main()
