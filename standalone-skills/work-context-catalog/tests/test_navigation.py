"""Offline jumps use real report destinations and do not expose active note markup."""
import base64
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import work_report as report


def sample():
    works = [dict(id=f'W{i}', title=f'주문 {i} 검토', sessions=1) for i in range(1, 6)]
    check = dict(id='D2', state='match', source='Python', place='자료.py 4행', count=1,
                 expect='n >= 1', quote='주문이 있으면', origin='사용자 기록 R1')
    logic = [dict(input=1, title='주문', checks=[check], structure={})]
    notes = [dict(id='K01', kind='personal-knowledge', text='주문이 있으면 검토합니다.',
                  count=1, topic='주문 확인', category='기준', detail_context='주문표 검토',
                  logic_input=1, decision_id='D2'),
             dict(id='K02', kind='personal-knowledge', text='예외 제외', count=1,
                  topic='주문 확인', logic_input=1, decision_id='D3'),
             dict(id='K03', kind='personal-knowledge', text='추가 검토', count=1,
                  topic='<script>위험</script>', category='[a](javascript:x)', case_index=99)]
    return {'account_map': dict(projects=[dict(id='P01', works=works, sessions=1)],
                                logic=logic, candidates=notes)}


class NavigationTests(unittest.TestCase):
    def test_stable_sources_and_escaped_headings(self):
        data = sample()
        page = report.render_report(data)
        md = report.render_markdown(data)
        self.assertIn('업무명으로 바로 이동', page)
        self.assertEqual(page.count('class="note-group"'), 2)
        self.assertEqual(md.count('#### 주문 확인'), 1)
        self.assertNotIn('href="javascript:', page)
        self.assertNotIn('[a](javascript:x)', md)
        for text in (page, md):
            self.assertNotIn('<script>', text)
            self.assertIn('주문표 검토', text)
            self.assertIn('#review-1-proof-D2', text)
            self.assertNotIn('#review-1-proof-D3', text)
            self.assertNotIn('#case-99', text)
            ids = re.findall(r' id="([^"]+)"', text)
            links = re.findall(r'(?:href="#|\]\(#)([\w-]+)', text)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(set(links) - set(ids), set())
        self.assertIn('href="#' + report.anchor('map-note', 'K01') + '"', page)

    def test_shared_markdown_is_used_verbatim(self):
        data = sample()
        text = report.render_markdown(data)
        with patch.object(report, 'render_markdown', side_effect=AssertionError('rendered twice')):
            page = report.render_report(data, markdown_text=text)
        self.assertIn(base64.b64encode(text.encode()).decode(), page)

    def test_empty_knowledge_and_short_lists(self):
        data = sample()
        data['account_map'].update(candidates=[], projects=[])
        page = report.render_report(data)
        self.assertNotIn('href="#map-notes"', page)
        self.assertNotIn('href="#map-work"', page)
        self.assertNotIn('href="#map-activities"', page)
        self.assertNotIn('업무명으로 바로 이동', page)
