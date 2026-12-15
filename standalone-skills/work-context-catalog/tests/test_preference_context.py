"""Preference context from synthetic user turns only, without reading any real profile."""
import unittest

from test_focus_actions import collect


def works(data):
    return {w['title']: w for p in data['projects'] for w in p['works']}


class PreferenceContextTests(unittest.TestCase):
    def test_same_turn_keeps_the_assignment_and_evidence(self):
        data = collect(['항상 한글로 답변해줘. 월별 입고량을 집계해줘.'])
        item, = works(data).values()
        self.assertEqual(item['title'], '월별 입고량 집계')
        self.assertEqual(item['candidates'], ['M01'])
        self.assertEqual(item['preference_basis'], {'M01': '같은 요청'})
        self.assertEqual(data['candidates'][0]['evidence'], ['S01:L1'])

    def test_previous_document_is_linked_without_counting_a_new_task(self):
        data = collect(['주간 생산 보고서를 작성해줘.', '앞으로 이 보고서는 결론부터 보여줘.'])
        work, = works(data).values()
        note, = data['candidates']
        self.assertEqual((work['request_count'], work['candidates']), (1, [note['id']]))
        self.assertEqual(work['preference_basis'][note['id']], '직전 업무 지칭')
        self.assertEqual((note['preference_scope'], note['evidence']), ('보고서', ['S01:L2']))
        self.assertEqual(len(data['focus_activities']), 1)

    def test_explicit_subject_beats_a_more_recent_unrelated_assignment(self):
        data = collect(['주간 생산 보고서를 작성해줘.', '입고량을 조회해줘.',
                        '주간 생산 보고서는 앞으로 결론부터 작성해줘.'])
        tasks = works(data)
        self.assertEqual(tasks['주간 생산 보고서 작성']['preference_basis'], {'M01': '업무명 명시'})
        self.assertEqual(tasks['입고량 조회']['candidates'], [])

    def test_generic_document_scope_never_implies_a_specific_work(self):
        data = collect(['주간 생산 보고서를 작성해줘.', '앞으로 보고서는 결론부터 작성해줘.'])
        self.assertEqual(data['candidates'][0]['preference_scope'], '보고서')
        self.assertEqual(works(data)['주간 생산 보고서 작성']['candidates'], [])
        note_only = collect(['나는 짧고 간결한 문장을 선호해.'])
        self.assertNotIn('preference_scope', note_only['candidates'][0])
        self.assertEqual(note_only['projects'], [])

    def test_explicit_activity_scope_is_kept_without_guessing_a_project(self):
        note, = collect(['앞으로 데이터 조회 시에는 조건부터 보여줘.'])['candidates']
        self.assertEqual(note['preference_scope'], '데이터 조회')
        data = collect(['출고 실적을 조회해줘.', '앞으로 출고 실적 조회할 때는 조건부터 보여줘.'])
        self.assertEqual(works(data)['출고 실적 조회']['preference_basis'], {'M01': '업무명 명시'})
        data = collect(['생산 보고서를 작성해줘.', '앞으로 이 보고서에는 결론부터 보여줘.'])
        self.assertEqual(works(data)['생산 보고서 작성']['preference_basis'], {'M01': '직전 업무 지칭'})

    def test_ambiguous_wrong_or_interrupted_references_remain_unassigned(self):
        request = '출하 보고서를 작성해줘.'
        note = '앞으로 이 보고서는 결론부터 작성해줘.'
        for sessions in (
                [[request, '출하 보고서를 검증해줘.', '앞으로 출하 보고서는 결론부터 작성해줘.']],
                [['재고 내역을 조회해줘.', note]],
                [[request, '/compact', note]],
                [[request, '다른 업무를 진행해줘.', note]],
                [[request], [note]],
                [['재고를 조회해줘. 다른 업무로 납기 보고서를 작성해줘.', note]],
                [[request, '교육 신청 인원은 취소 건을 제외한다.']]):
            with self.subTest(sessions=sessions):
                data = collect(*sessions)
                self.assertEqual(len(data['candidates']), 1)
                self.assertTrue(works(data))
                self.assertFalse(any(w['candidates'] for w in works(data).values()))

    def test_deduplicated_preference_retains_each_explicit_work(self):
        note = '앞으로 그 결과는 결론부터 보여줘.'
        data = collect(['생산 보고서를 작성해줘.', note, '재고 실적을 검증해줘.', note])
        candidate, = data['candidates']
        self.assertEqual(candidate['count'], 2)
        self.assertEqual(candidate['evidence'], ['S01:L2', 'S01:L4'])
        self.assertEqual(len(works(data)), 2)
        for entry in works(data).values():
            self.assertEqual(entry['preference_basis'], {'M01': '직전 업무 지칭'})
            self.assertEqual(entry['candidates'], ['M01'])
