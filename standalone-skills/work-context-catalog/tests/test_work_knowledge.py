import json
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_knowledge import analyze


def source(sid, kind, text, **meta):
    return {'id': sid, 'kind': kind, 'label': sid, 'locator': 'scope/session line 4', 'text': text, **meta}


def bundle(*workflows):
    return {'version': 1, 'coverage': {'scanned_sessions': len(workflows)}, 'workflows': [
        {'id': f'job-{i}', 'title': '설비 불량 분석', 'sources': list(sources)} for i, sources in enumerate(workflows, 1)]}


class WorkKnowledgeTest(unittest.TestCase):
    def test_requested_steps_and_defect_data_have_different_evidence_from_the_actual_attempt(self):
        evidence = bundle([
            source('req', 'request', 'LOT별 불량 수를 조회하고 제품별로 비교해줘. 정비 기간은 제외해줘.'),
            source('mcpcall', 'tool_call', '조회 조건: 정비 기간 필터', tool='mcp__fab__query', status='returned'),
            source('mcpresult', 'tool_result', '결과 컬럼: 설비 ID, 자재 LOT, 불량 수량', status='returned'),
            source('skill', 'skill', '## 업무 절차\n- 비교군의 공정 조건을 확인\n## 예외\n- 재검은 최종 판정만 집계', status='reference', role='guide'),
            source('file', 'markdown', '## 산출물\n- 설비별 불량률 비교표', label='defects.md', role='output', status='observed'),
            source('assistant', 'assistant', '## 업무 절차\n원인 단정: 사실이 아님'),
        ])
        result = analyze(evidence)['workflows'][0]
        procedure = result['facts']['procedure']
        self.assertTrue(any('제품별로 비교' in x['text'] and x['status'] == 'documented' and x['refs'] == ['req'] for x in procedure))
        self.assertTrue(any('mcp__fab__query' in x['text'] and x['status'] == 'observed' and x['refs'] == ['mcpcall'] for x in procedure))
        self.assertTrue(any('재검' in x['text'] and x['refs'] == ['skill'] for x in result['facts']['constraints']))
        self.assertTrue(any('설비 ID' in x['text'] and x['status'] == 'observed' and x['refs'] == ['mcpresult'] for x in result['facts']['data']))
        self.assertTrue(any('defects.md' in x['text'] and x['refs'] == ['file'] for x in result['facts']['outputs']))
        self.assertFalse(any('원인 단정' in x['text'] for x in procedure))
        self.assertFalse(result['gaps'])

    def test_redacts_evidence_and_retains_unconfirmed_document_as_reference(self):
        evidence = bundle([
            source('guide', 'skill', '---\npassword: bad-meta\n---\n## 필요 데이터\n```sh\nfoo-secret-bar\n```\n- 재검 판정\n- Authorization: Bearer private-token-value'),
            source('file', 'markdown', '## 산출물\n- 파일 /srv/fab/private.md이며 user@example.com에게 공유',
                   label='검토 결과.md', locator=r'C:\My folder\defects.md', role='output', status='reference'),
        ])
        report = analyze(evidence)
        serialized = json.dumps(report, ensure_ascii=False)
        for private in ('bad-meta', 'foo-secret-bar', 'private-token-value', '/srv/fab/private.md', 'user@example.com', 'My folder'):
            self.assertNotIn(private, serialized)
        workflow = report['workflows'][0]
        self.assertTrue(all('text' not in item for item in workflow['sources']))
        self.assertTrue(all(item['status'] == 'documented' for item in workflow['facts']['outputs']))
        self.assertTrue(any('절차' in gap for gap in workflow['gaps']))

    def test_natural_requests_separate_business_rules_and_deliverables_from_the_retry_step(self):
        evidence = bundle([
            source('request', 'request', 'LOT가 비면 집계에서 제외하고 검토 목록에 남겨줘. '
                   '결과는 보고/입고검증.md에 작성해줘. 필요한 데이터는 LOT 번호, 입고일, 수량, 입고 상태야.'),
            source('correction', 'request', '그 결과를 바탕으로 입고 데이터 다시 조회해줘. '
                   '대기 상태는 확정 수량에 합산하지 말고 별도로 적어줘.'),
            source('query', 'tool_call', '테이블: receipt_line\n조회 조건 필드: receipt_date\n필요 데이터: lot_id, receipt_status',
                   tool='mcp__warehouse__query', status='returned'),
            source('result', 'tool_result', '반환 행 수: 12', status='returned'),
        ])
        facts = analyze(evidence)['workflows'][0]['facts']
        self.assertEqual(facts['procedure'][0]['text'], '그 결과를 바탕으로 입고 데이터 다시 조회한다')
        self.assertTrue(any('합산하지 말고' in fact['text'] and fact['refs'] == ['correction'] for fact in facts['constraints']))
        self.assertFalse(any('다시 조회' in fact['text'] for fact in facts['data']))
        self.assertTrue(any(fact['text'] == '테이블 - receipt_line' and fact['refs'] == ['query'] for fact in facts['data']))
        self.assertTrue(any('입고검증.md' in fact['text'] and fact['refs'] == ['request'] for fact in facts['outputs']))
        self.assertTrue(any(fact['text'] == '반환 행 수 - 12' and fact['status'] == 'observed' for fact in facts['outputs']))

    def test_model_draft_can_add_a_candidate_but_not_invent_evidence_or_raise_certainty(self):
        evidence = bundle([source('a', 'request', '## 필요 데이터\n- LOT')], [source('b', 'request', '## 필요 데이터\n- 조별 코드')])

        def draft(ref, status=None):
            claim = {'text': '기존 LOT 기준을 상세 비교할 후보', 'refs': [ref]}
            if status is not None:
                claim['status'] = status
            return {'version': 1, 'workflows': [{'id': 'job-1', 'facts': {'data': [claim]}}]}

        result = analyze(evidence, draft('a'))['workflows'][0]['facts']['data']
        self.assertEqual([x['status'] for x in result], ['documented', 'proposed'])
        for invalid in (draft('b'), draft('missing'), draft('a', status='observed')):
            with self.assertRaises(ValueError):
                analyze(evidence, invalid)
        evidence['workflows'][0]['sources'].append({'id': 'a', 'kind': 'request', 'text': 'duplicated source'})
        with self.assertRaises(ValueError):
            analyze(evidence)


if __name__ == '__main__':
    unittest.main()
