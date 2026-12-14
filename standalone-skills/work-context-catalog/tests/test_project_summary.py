"""Project map grouping preserves source records without inferring execution order."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_project_summary import project_summary


def chart(*steps, decision=False):
    return dict(steps=[dict(label=label, status='요청만 확인') for label in steps],
                decisions=[{'id': 'D1', 'after': 'S1'}] if decision else [])


def summary(*works, pid='P53'):
    return project_summary(dict(id=pid, works=list(works)))


class ProjectSummaryTests(unittest.TestCase):
    def test_procedures_lead_even_when_the_map_itself_was_requested_more_often(self):
        review = dict(title='요청 조건과 구현 대조', purpose='업무 분석과 기준 검토', sessions=8,
                      flows=[chart('이전 업무 기록 분석', '요청 대비 실제 조건 대조', '보고서 작성')])
        account = dict(title='출고 정산 차이 검증', purpose='업무서 기반 처리', sessions=2,
                       flows=[chart('출고 정산 차이 조회', '정산 자료 결합', '차이 검증', '보고서 작성')])
        single = dict(title='보충 대상 판정', flows=[chart('보충 대상 판정')],
                      sequence=['결과 확인', '결과물 작성', '내용 분석', '집계 및 계산'])
        supply = dict(title='납기 재고 보충', flows=[chart('재고 조회', '자료 전처리', '보충 보고서 작성')])
        quality = dict(title='생산 품질 판정', flows=[chart('생산 품질 판정', decision=True)])
        notes = dict(title='업무 기준 확인', purpose='기준 관리', candidates=['K01'], evidence=['S01'])
        works = [review, account, single, supply, quality, notes]
        before = deepcopy(works)
        view = summary(*works)
        self.assertEqual(view['label'], 'P53(출고 정산 차이 등)')
        self.assertEqual(view['description'], '출고 정산 차이 검증, 납기 재고 보충, 생산 품질 판정')
        self.assertEqual(view['processes'], [account, supply, quality])
        self.assertEqual(view['other'], [review, single, notes])
        self.assertIs(view['processes'][0], account)
        self.assertIs(view['other'][-1], notes)
        self.assertEqual(works, before)

    def test_do_not_stitch_different_requests_or_count_lookups_as_a_process(self):
        checks = dict(title='출하 현황 확인', flows=[chart('품목 조회', '위치 검색', '잔량 확인', '실적 대조')])
        separate = dict(title='출하량 집계', flows=[chart('주문 조회'), chart('출하량 집계')],
                        actions=[dict(label='주문 조회'), dict(label='출하량 집계')])
        repeats = dict(title='출하표 작성', flows=[chart('출하표 작성', '출하표 작성')], sessions=12)
        view = summary(checks, separate, repeats)
        self.assertFalse(view['processes'])
        self.assertEqual(view['other'], [checks, separate, repeats])
        self.assertNotIn('→', view['description'])

    def test_independent_branches_and_legacy_drafts(self):
        retry = dict(title='교재 누락 확인', flows=[chart('교재 확인'), chart('교재 확인', decision=True)])
        old = dict(title='교육 신청 집계 및 명단 작성',
                   sop=dict(steps=[{'action': '신청자 조회'}, {'action': '교육 신청 집계'}]))
        view = summary(retry, old, pid='P00')
        self.assertEqual(view['label'], 'P00(작업 위치 미확인 또는 혼합)')
        self.assertEqual(view['processes'], [retry, old])
        self.assertFalse(view['other'])
        self.assertEqual(summary(old)['label'], 'P53(교육 신청)')

    def test_no_topic_inferred_from_tools_skills_or_raw_data(self):
        unknown = dict(title='업무 대상 미확인', tools=['PrivateTool'], request_count=150,
                       sequence=['자료 읽기', '내용 분석', '결과물 작성'])
        hint = dict(title='출고 승인', actions=[dict(basis='skill', status='possible')],
                    flows=[chart('출고 조회', '출고 승인')])
        raw = dict(title='C:/private/plan.xlsx', flows=[chart('매출 집계', '보고서 작성')])
        view = summary(unknown, hint, raw)
        self.assertFalse(view['processes'])
        self.assertEqual(view['other'], [unknown, hint, raw])
        self.assertEqual(view['label'], 'P53(기타 기록)')
        self.assertEqual(view['description'], summary()['description'])

    def test_unassigned_helpers_do_not_override_requested_work(self):
        catalog = dict(title='분기별 처리 이력 HTML 문서 작성', has_assignment=False,
                       flows=[chart('분기별 처리 이력 검증', 'HTML 문서 작성')])
        export = dict(title='등록 데이터 CSV 작성', flows=[chart('등록 데이터 조회', 'CSV 작성')],
                      actions=[dict(label=label, basis='observed') for label in ('등록 데이터 조회', 'CSV 작성')])
        user = dict(title='공정별 수율 주간 보고서 작성', has_assignment=True,
                    flows=[chart('공정별 수율 집계', '주간 보고서 작성')])
        view = summary(catalog, export, user)
        self.assertEqual(view['label'], 'P53(공정별 수율)')
        self.assertEqual(view['description'], user['title'])
        self.assertEqual(view['processes'], [user])
        self.assertEqual(view['other'], [catalog, export])
        self.assertEqual(summary(dict(export, has_assignment=True))['other'], [])

    def test_topic_keeps_a_short_subject_and_distinguishes_single_tasks(self):
        self.assertEqual(summary(dict(title='주간 보고서 갱신'))['label'], 'P53(주간 보고서)')
        view = summary(dict(title='납기 재고 보충'), dict(title='납기 재고 조회'))
        self.assertEqual(view['label'], 'P53(납기 재고)')
        self.assertEqual(view['description'], '납기 재고 보충, 납기 재고 조회')
        self.assertFalse(view['processes'])

    def test_bounded_titles_are_separate_from_the_original_work(self):
        title = '동부 지역 월별 교육 신청 유형별 분석 및 교육 인원 대비 대기 인원과 미등록 인원 추이 비교 보고서 작성'
        work = dict(title=title, flows=[chart('교육 신청 분석', '보고서 작성')])
        view = summary(work)
        self.assertLessEqual(len(view['label']), 20)
        self.assertLessEqual(len(view['description']), 65)
        self.assertEqual(view['processes'][0]['title'], title)
