"""Navigation is based on evidence, never a bare decision number."""
import re
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import work_decision_view as view


def report(i=1):
    checks = [dict(id='D2', quote='수량 < 5', source='Python', place='집계.py 10행',
                   source_text='qty < 8', expect='qty < 5', count=1, state='different'),
              dict(id='D2', quote='수량 < 5', source='Excel', place='표.xlsx / 결과!C2:C5',
                   source_text='=IF(B2<5,1,0)', source_location='결과!C2', expect='qty < 5',
                   count=4, state='match'),
              dict(id='D3', quote='최대 두 번', source='Python', place='집계.py 12행',
                   source_text='n >= 2', expect='n >= 2', count=1, state='match')]
    return dict(input=i, title='점검 <script>', shape='sample', checks=checks, decision_context={
        'D2': dict(label='수량', trace=True, record='aa:L7'),
        'D3': dict(label='상한', trace=True, parent='D2', retry=True, hold=True)})


class DecisionView(unittest.TestCase):
    def test_two_reports_same_node_names_independent_targets(self):
        a, b = report(), report(2)
        b['decision_context']['D3'].pop('retry')
        page = ''.join(view.report_html([a, b]))
        ids = re.findall(r' id="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(re.findall('href="#([^"]+)"', page)) - set(ids))
        self.assertIn('href="#review-2-proof-D2"', page)
        self.assertNotIn('proof-D1', page)
        self.assertNotIn('<script>', page)
        self.assertIn('qty &lt; 8', page)
        self.assertIn('=IF(B2&lt;5,1,0)', page)
        self.assertIn('대표 셀 C2', page)
        self.assertEqual(len(re.findall(r'class="wf-wire [^"]*\breturn\b', page)), 1)
        md = '\n'.join(view.diagram_markdown(a))
        self.assertIn('flowchart TD', md)
        self.assertIn('D3', md)
        self.assertNotIn('D1', md)

    def test_unrelated_same_ids_and_ambiguous_versions(self):
        def case():
            return dict(shape='sample', flow={'decisions':[{'id':'D2'}]}, source_sites={'D2':True})
        first = case()
        group = report()
        self.assertFalse(view.case_links(first, [group]))
        view.connect_versions({'logic':[group], 'cases':[first]})
        self.assertEqual(group['similar_nodes'], ['D2'])
        page = ''.join(view.report_html([group]))
        self.assertIn('href="#case-1-map-D2"', page)
        self.assertNotIn('href="#case-1-map-D3"', page)
        for data in [{'logic':[report()], 'cases':[case(),case()]},
                     {'logic':[report(),report(2)], 'cases':[case()]}]:
            view.connect_versions(data)
            self.assertTrue(all('similar_input' not in c for c in data['cases']))
            self.assertTrue(all('similar_case' not in r for r in data['logic']))

    def test_require_unique_request_and_line(self):
        chart = {'decisions':[dict(id='D1', condition='수량 < 5', refs=['S01:L7'])]}
        data = {'history_aliases':{'aa':'S01'}, 'logic':[report()]}
        self.assertEqual(view.session_links(chart, data)['D1'][0], 'review-1-proof-D2')
        data['history_aliases']['aa'] = 'S02'
        self.assertFalse(view.session_links(chart, data))
        data['history_aliases']['aa'] = 'S01'
        data['logic'].append(report(2))
        self.assertFalse(view.session_links(chart, data))
