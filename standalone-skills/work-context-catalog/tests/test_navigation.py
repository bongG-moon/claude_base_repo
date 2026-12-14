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

    def test_tab_targets_separate_preference_and_domain_knowledge(self):
        data = sample()
        data['account_map']['candidates'].append(dict(
            id='M01', kind='personal-memory', text='요약을 먼저 읽습니다.', count=2, topic='주문 확인'))
        page, doc = report.render_report(data), report.render_markdown(data)
        self.assertIn('href="#map-summary">요약</a>', page)
        self.assertNotIn('맨 위', page)
        self.assertIn('href="#map-preferences">개인 선호</a>', page)
        self.assertIn('href="#map-notes">업무 지식</a>', page)
        memory, knowledge = page.split('id="map-preferences"', 1)[1].split('id="map-notes"', 1)
        self.assertIn('요약을 먼저 읽습니다.', memory)
        self.assertNotIn('주문이 있으면 검토합니다.', memory)
        self.assertIn('주문이 있으면 검토합니다.', knowledge)
        self.assertNotIn('요약을 먼저 읽습니다.', knowledge)
        self.assertIn('### 개인 선호\n', doc)
        self.assertIn('### 업무 지식\n', doc)
        self.assertNotIn('<script', page)
        self.assertEqual(len(re.findall(r' id="([^"]+)"', page)), len(set(re.findall(r' id="([^"]+)"', page))))

    def test_project_label_and_collapsed_other_group_keep_each_original_target(self):
        data = sample()
        project = data['account_map']['projects'][0]
        project['id'] = 'P53'
        project['works'].append(dict(id='W06', title='교육 신청 집계', sessions=1,
            sop=dict(steps=[dict(action='교육 신청 조회'), dict(action='신청 인원 집계')])))
        page, doc = report.render_report(data), report.render_markdown(data)
        self.assertIn('P53(교육 신청)', page)
        self.assertIn('업무 프로세스<b>1</b>', page)
        self.assertEqual(page.count('<details class="map-other">'), 1)
        self.assertIn('단순 요청과 미분류 작업 <b>5건', page)
        self.assertIn('단순 요청과 미분류 작업 (5건)', doc)
        for i in range(1, 7):
            target = report.anchor('map-work', f'P53/W0{i}' if i==6 else f'P53/W{i}')
            for result in page, doc:
                self.assertEqual(result.count(f'id="{target}"'), 1)

    def test_case_shortcut_requires_unique_version_and_request_line(self):
        work = dict(title='교육 신청', flows=[dict(refs=['S02:L5'])])
        case = dict(title='교육 신청', matched=True, requests=['S02:L5'])
        self.assertEqual(report._matched_case(work, dict(cases=[case])), (1,case))
        for incorrect in (dict(case, matched=False), dict(case, requests=['S02:L6']), dict(case, title='교육비')):
            self.assertIsNone(report._matched_case(work, dict(cases=[incorrect])))
        self.assertIsNone(report._matched_case(work, dict(cases=[case,case])))
