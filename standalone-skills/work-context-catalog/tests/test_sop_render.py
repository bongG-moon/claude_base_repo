"""SOP drafts are reviewable evidence, including in document-only exports."""
import base64
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_report import render_markdown, render_report


def fixture():
    work = {
        'id': 'W01', 'title': '주간 실적 보고', 'sessions': 1, 'evidence': ['S01:L2'],
        'actions': [
            dict(label='합격률 산출', basis='observed', status='result', count=2, evidence=['S01:L5']),
            dict(label='파일 저장', basis='observed', status='error', count=1, evidence=['S01:L8']),
            dict(label='메일 전송', basis='skill', status='possible', count=1, evidence=[]),
        ],
        'sop': {
            'objective': '실적 차이 확인', 'trigger': '매주', 'input': '전주와 금주 실적',
            'steps': [{'action': '합격률 산출', 'status': '응답 확인'},
                      {'action': '공정별 차이 설명', 'status': '요청만 확인'}],
            'check': '재검사 제외', 'handoff': '보고서 <script> & 초안',
            'evidence': ['S01:L2', 'S09:L1'],
        }}
    sid = 'a' * 64
    return {'documents_only': True, 'sessions': [{'id': sid}],
            'account_map': {'session_ids': {'S01': sid},
                            'projects': [{'id': 'P01', 'sessions': 1, 'works': [work]}]}}


class SopRenderTests(unittest.TestCase):
    def test_draft_shows_evidence_without_duplicate_action_or_implied_approval(self):
        report = fixture()
        for text in (render_markdown(report), render_report(report)):
            self.assertIn('SOP 초안', text)
            self.assertIn('담당자 검토 전', text)
            self.assertIn('검토하고 승인', text)
            self.assertLess(text.index('실적 차이 확인'), text.index('합격률 산출'))
            self.assertEqual(text.count('합격률 산출'), 1)
            for label in ('전주와 금주 실적', '매주', '응답 확인', '요청만 확인', '재검사 제외',
                          '기록 2회', 'S01:L5', 'S09:L1', '오류 확인', '수행 미확인', '메일 전송'):
                self.assertIn(label, text)
            self.assertIn('&lt;script&gt; &amp; 초안', text)
            self.assertNotIn('<script>', text)

    def test_documents_only_keeps_embedded_copy_without_missing_artifact_links(self):
        for report in (fixture(), {'documents_only': True, 'knowledge_analysis': {}}):
            page, doc = render_report(report), render_markdown(report)
            encoded = re.search(r'href="data:text/markdown;charset=utf-8;base64,([^"]+)"', page)[1]
            self.assertEqual(base64.b64decode(encoded).decode('utf8'), doc)
            for name in ('catalog.json', '업무동작.json', '개인화후보.json'):
                self.assertNotIn(name, page + doc)

    def test_non_sop_export_preserves_original_action_and_catalog_guidance(self):
        report = fixture()
        del report['documents_only']
        del report['account_map']['projects'][0]['works'][0]['sop']
        for text in (render_markdown(report), render_report(report)):
            self.assertNotIn('SOP 초안', text)
            self.assertIn('catalog.json', text)
            self.assertIn('합격률 산출', text)


if __name__ == '__main__':
    unittest.main()
