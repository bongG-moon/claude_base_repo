from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_project_flow import project_flows
from work_report import _flow_view, _knowledge_sources
from work_structure import build_flow


def charts(flow, evidence, domain=None):
    sources = _knowledge_sources({'sources': evidence}, 7)
    _, steps, branches = _flow_view(flow, sources, 7)
    return project_flows(steps, branches, domain or {}, sources)


class ProjectFlows(unittest.TestCase):
    def test_extracted_retry_and_documented_check_are_separate(self):
        sources = [
            dict(id='a', kind='tool_call', status='error', tool='lookup', locator='세션 A / JSONL 2행'),
            dict(id='b', kind='tool_result', status='error', tool='lookup', locator='세션 A / JSONL 3행 / 호출 2행의 응답'),
            dict(id='c', kind='tool_call', status='returned', tool='lookup', locator='세션 A / JSONL 4행'),
            dict(id='d', kind='request', text='출고량 대조\n차이가 0인가?\n예: 보고서 확정\n아니오: 집계 확인'),
        ]
        doc = dict(refs=['d'], status='documented')
        flow = build_flow(sources, {'procedure': [dict(text='출고량 대조', **doc)]}, lambda text, n: text[:n])
        domain = dict(terms=[dict(term='LOT', meaning='제조 묶음', conflict=True, **doc)],
                      rules=[dict(kind='validation', text='차이가 0인가? 예 → 보고서 확정', **doc),
                             dict(kind='decision', text='다른 업무', refs=['unknown'], status='documented')])
        actual, documented = charts(flow, sources, domain)
        self.assertEqual((actual['lane'], documented['lane']), ('observed', 'documented'))
        self.assertEqual(actual['knowledge'], [])
        retry = actual['decisions'][0]
        self.assertEqual((retry['after'], retry['paths'][0]['kind'], retry['paths'][0]['target']),
                         ('S1', 'retry', 'S2'))
        check = documented['decisions'][0]
        self.assertEqual((check['after'], check['basis'], check['refs']), ('S1', '요청 조건', ['4']))
        self.assertEqual([p['target'] for p in check['paths']], ['', ''])
        self.assertEqual([p['refs'] for p in check['paths']], [['4'], ['4']])
        self.assertEqual(len(retry['paths']), 1)
        rule, term = documented['knowledge']
        self.assertEqual((rule['decision'], rule['basis']), ('D1', '사용자 진술'))
        self.assertIn('상충', term['label'])
        self.assertEqual(term['decision'], '')

    def test_only_cited_links_inside_same_lane(self):
        sources = [dict(id='e', kind='markdown', text='원본 비공개')]
        doc = dict(refs=['e'], status='documented')
        proposed = dict(refs=['e'], status='proposed')
        flow = dict(steps=[dict(id='a', text='대조', **doc), dict(id='x', text='제안', **proposed),
                           dict(id='b', text='확정', **doc)],
                    branches=[dict(after='a', condition='일치 여부', paths=[
                        dict(action='대조 반복', target='a', **doc), dict(action='확정', target='b', **doc),
                        dict(action='보류', target='x', **doc), dict(action='종료', target='END', **doc),
                        dict(action='미확인 타깃', target='S2', **doc), dict(action='대기', target='HOLD', **doc),
                        dict(action='경로 혼합 금지', target='b', **proposed)], **doc),
                        dict(after='missing', condition='배치 금지', paths=[], **doc),
                        dict(after='a', condition='근거 없는 조건', refs=['z'], status='documented')])
        result = charts(flow, sources)
        document, candidate = result
        self.assertEqual(candidate['steps'][0]['id'], 'S1')
        self.assertEqual(candidate['steps'][0]['source_index'], 2)
        self.assertEqual([step['source_index'] for step in document['steps']], [1, 3])
        self.assertFalse(candidate['decisions'])
        self.assertEqual(len(document['decisions']), 1)
        paths = document['decisions'][0]['paths']
        self.assertEqual([(p['target'], p['kind']) for p in paths],
                         [('S1', 'repeat'), ('S2', 'next'), ('', 'review'), ('END', 'stop'), ('', 'review'),
                          ('HOLD', 'review')])
        self.assertNotIn('원본 비공개', str(result))

    def test_single_documented_option_and_unknown_destination_preserve_only_actual_evidence(self):
        evidence = [dict(id=k, kind='markdown') for k in ['step', 'question', 'answer']]
        doc = dict(status='documented')
        path = dict(action='보고서 작성', refs=['answer', 'unknown', 'answer'], target=[], **doc)
        branch = dict(after='x', refs=['question'], **doc)
        flow = dict(steps=[dict(id='x', text='출고 수량 대조', refs=['step', 'step', 'unknown'], **doc)],
                    branches=[dict(condition='차이가 없으면', paths=[path], **branch),
                              dict(condition='기준표가 없다면', paths=[], **branch)])
        chart, = charts(flow, evidence)
        single, empty = chart['decisions']
        self.assertEqual(chart['steps'][0]['refs'], ['1'])
        self.assertEqual(single['refs'], ['2'])
        self.assertEqual([(p['target'], p['refs']) for p in single['paths']], [('', ['3']), ('', [])])
        self.assertEqual(single['paths'][1]['label'], '그 외')
        self.assertEqual([(p['target'], p['refs']) for p in empty['paths']], [('', [])])
        self.assertNotIn('HOLD', str(chart))

    def test_unknown_position_is_left_for_detail_view(self):
        self.assertEqual(charts({'branches': [dict(after='', condition='위치 불명', refs=['e'],
                                                   status='proposed')]}, [dict(id='e', kind='request')]), [])
