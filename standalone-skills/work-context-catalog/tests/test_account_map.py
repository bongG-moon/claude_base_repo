"""Offline, bidirectional account-map rendering with untrusted labels."""
from collections import Counter
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_report import render_report, render_markdown


def fixture():
    sid = 'a' * 64
    return {'sessions': [{'id': sid, 'topics': ['자료 조회']}], 'account_map': {
        'session_ids': {'S01': sid, 'S09': 'b' * 64},
        'projects': [
            {'id': 'P01', 'sessions': 2, 'works': [
                {'id': 'W01', 'title': '주간 실적 분석', 'sessions': 2, 'tools': ['Read', 'Bash'],
                 'evidence': ['S01'], 'candidates': ['M01', 'K01']},
                {'id': 'W02', 'title': '보고서 생성', 'sessions': 1, 'tools': ['Write'],
                 'evidence': ['S09'], 'candidates': []}]},
            {'id': 'P00', 'sessions': 1, 'works': [
                {'id': 'W01', 'title': '설비 현황', 'sessions': 1, 'tools': [],
                 'evidence': ['S01'], 'candidates': ['M01', 'K99']}]}],
        'candidates': [
            {'id': 'M01', 'kind': 'personal-memory', 'text': '보고서는 한글로 작성합니다.',
             'evidence': ['S01:L8', 'S09:L7'], 'count': 2},
            {'id': 'K01', 'kind': 'personal-knowledge', 'text': '실적은 취소 건을 제외합니다.',
             'evidence': ['S01:L12'], 'count': 1}],
        'partial': True, 'omitted': 4}}


class AccountMapReportTests(unittest.TestCase):
    def test_actions_are_prominent_and_hints_are_not_observed_work(self):
        report = fixture()
        data = report['account_map']
        work = data['projects'][0]['works'][0]
        actions = [
            dict(label='공정별 수율 집계', basis='request', status='result', count=3, evidence=['S01:L8']),
            dict(label='이상 설비 선별', basis='skill_args', status='invoked', count=1, evidence=['S01:L9']),
            dict(label='실적표 저장', basis='observed', status='error', count=1, evidence=['S01:L10']),
            dict(label='보고서 일괄 발송', basis='skill', status='possible', count=11, evidence=[])]
        work.update(request_count=3, sequence=['조회', '집계'], actions=actions)
        data['activities'] = [dict(a, sessions=2, projects=1, links=[['P01', 'W01'], ['P02', 'W10']])
                              for a in actions]
        page, doc = render_report(report), render_markdown(report)
        for text in (page, doc):
            summary = text.split('어떤 일을 맡겼나요?', 1)[1].split('프로젝트별 업무 지도', 1)[0]
            self.assertIn('공정별 수율 집계', summary)
            self.assertIn('응답 확인', summary)
            self.assertIn('오류 확인', summary)
            self.assertIn('스킬에 전달한 조건', summary)
            self.assertIn('P01 / W01', summary)
            self.assertNotIn('P02 / W10', summary)
            self.assertNotIn('보고서 일괄 발송', summary)
            self.assertIn('수행 미확인', text)
            self.assertIn('보고서 일괄 발송', text)
            self.assertIn('기록 3회', text)
            self.assertIn('요청 3건', text)
            self.assertIn('S01:L10', text)
            self.assertLess(text.index('공정별 수율 집계'), text.index('대표 요청 순서'))
            details = text.split('<summary>근거와 사용 도구</summary>', 1)[1].split('</details>', 1)[0]
            self.assertIn('Bash', details)
            self.assertIn('대표 요청 순서', details)

    def test_bidirectional_links_and_resolved_sources(self):
        report = fixture()
        page = render_report(report)
        self.assertNotIn('<details class="map-project"', page)
        self.assertEqual(page.count('<details class="map-other">'), 1)
        self.assertEqual(page.count('class="one-off-project"'), 2)
        self.assertLess(page.index('id="account-map"'), page.index('id="sessions"'))
        self.assertIn('href="#session-' + 'a' * 64 + '">S01:L8</a>', page)
        self.assertNotIn('href="#session-' + 'b' * 64, page)
        self.assertNotIn('<script', page)
        markdown = render_markdown(report)
        for text in (page, markdown):
            self.assertIn('지도에서 생략한 항목 4개', text)
            self.assertIn('일부 기록만 분석', text)
            self.assertIn('작업 위치 미확인 또는 혼합', text)
            self.assertIn('취소 건을 제외', text)
            self.assertIn('자동으로 저장하지 않습니다', text)
            self.assertIn('S09:L7', text)
            self.assertNotIn('업무 지식 K99', text)
            self.assertNotIn('[K99](#', text)
            ids = Counter(re.findall(r' id="([^"]+)"', text))
            refs = re.findall(r'(?:href="#|\]\(#)((?:map-note|map-work|session)-[a-f0-9]+)', text)
            self.assertGreaterEqual(len(refs), 9)
            self.assertTrue(all(ids[ref] == 1 for ref in refs))

    def test_data_cannot_create_markup_or_external_links(self):
        report = fixture()
        attack = '<script>alert(1)</script> [go](javascript:abc)'
        data = report['account_map']
        data['projects'][0]['id'] = attack
        bad = dict(label=attack, basis=attack, count=attack, status=attack, evidence=[attack])
        data['activities'] = [dict(bad, sessions=attack, projects=attack, links=[[attack, 'W01']])]
        data['projects'][0]['works'][0].update(title=attack, tools=[attack], evidence=[attack],
                                               actions=[bad, dict(bad, basis='skill')])
        data['candidates'][0].update(text=attack, count=attack)
        for text in (render_report(report), render_markdown(report)):
            self.assertNotIn('<script', text)
            self.assertIn('&lt;script&gt;', text)
            self.assertNotIn('href="javascript:', text)
        self.assertNotIn('[go](javascript:', render_markdown(report))

    def test_empty_and_legacy_reports(self):
        self.assertNotIn('id="account-map"', render_report({}))
        self.assertNotIn('프로젝트별 업무 지도', render_markdown({}))
        empty = render_report({'account_map': {'projects': [], 'candidates': []}})
        self.assertIn('연결할 업무나 기억, 지식 후보가 없습니다', empty)
        self.assertNotIn('href="#map-notes"', empty)
