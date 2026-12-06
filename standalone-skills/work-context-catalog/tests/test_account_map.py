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
    def test_bidirectional_links_and_resolved_sources(self):
        report = fixture()
        page = render_report(report)
        self.assertIn('<details class="map-project" open>', page)
        self.assertIn('<details class="map-project">', page)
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
        data['projects'][0]['works'][0].update(title=attack, tools=[attack], evidence=[attack])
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
