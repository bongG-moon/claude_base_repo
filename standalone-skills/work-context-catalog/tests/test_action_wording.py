"""Exercise the request filter on disposable, Korean-language conversations."""
import unittest

from test_focus_actions import collect, labels
from work_actions import business_intent


class ActionWordingTests(unittest.TestCase):
    def test_progress_setup_and_help_are_not_assignments(self):
        for text in (
            '수고했어.', '다시 확인해줘', '한 번 더 확인해줘', '현재 상태를 확인해줘',
            '작업 진행 상황을 확인해줘', '그 결과를 다시 확인해줘', '간단히 요약해줘',
            '도구 준비 상태를 확인해줘', 'MCP 연결 상태를 확인해줘',
            '사용 가능한 스킬을 확인해줘', '도구를 사용할 수 있는지 확인해줘',
            '부서별 인원 집계 방법만 설명해줘', '보고서를 작성할 수 있는지 알려줘',
            '보고서를 작성할 필요 없어', '보고서 작성 안 해도 돼',
        ):
            with self.subTest(text=text):
                context = {}
                self.assertEqual(business_intent(text, context=context), '')
                self.assertEqual(context, {'assignment': 'support'})
        data = collect(['/report-audit 보고서 검증 방법만 설명해줘', '현재 진행상황을 확인해줘'])
        self.assertEqual(data['activities'], [])
        self.assertEqual(data['focus_activities'], [])

    def test_real_assignment_survives_before_or_after_excluded_clause(self):
        for text in (
            '고마워, 재고를 조회해줘', '재고를 조회한 뒤 보고서는 작성하지 마.',
            '재고를 조회한 후 보고서 작성은 안 해도 돼.', '재고를 조회해줘. 메일로 공유 안 해도 돼.',
            '보고서는 작성할 필요 없고 재고를 조회해줘.', '재고를 조회하고 보고서는 작성할 필요 없어.',
            '도구 준비 상태를 확인하고 재고를 조회해줘.', '보고서 작성 방법만 알려주고 재고를 조회해줘.',
            '재고를 조회하고 보고서 작성이 가능한지 알려줘.',
        ):
            with self.subTest(text=text):
                data = collect([text])
                self.assertEqual(set(labels(data)), {'재고 조회'})
                self.assertEqual(set(labels(data, 'activities')), {'재고 조회'})
                self.assertEqual(data['projects'][0]['works'][0]['title'], '재고 조회')

    def test_repeated_request_keeps_counts_and_distinct_targets(self):
        data = collect(['출고 수량을 확인해줘', '출고 수량을 다시 한번 확인해줘',
                        '출고 수량을 다시 한 번 확인해줘', '입고 수량을 확인해줘'])
        for scope in ('activities', 'focus_activities'):
            self.assertEqual({key: row['count'] for key, row in labels(data, scope).items()},
                             {'출고 수량 확인': 3, '입고 수량 확인': 1})

    def test_permissions_conditions_and_named_work_remain_visible(self):
        for text, expected in (
            ('MCP 사용 권한을 확인해줘', 'MCP 사용 권한 확인'),
            ('주문 진행 상황을 확인해줘', '주문 진행 상황 확인'),
            ('부서별 인원 집계 방법을 정리해줘', '부서별 인원 집계 방법 정리'),
            ('보고서를 작성해 줄 수 있어?', '보고서 작성'),
            ('기준이 “발송하지 마”이면 보류 대상으로 판정해줘.', '보류 대상 판정'),
        ):
            with self.subTest(text=text):
                self.assertEqual(set(labels(collect([text]))), {expected})
        # A slash runner or an invoked skill may supply the only actual evidence.
        for text in ('', '진행해줘'):
            context = {}
            business_intent(text, context=context)
            self.assertNotIn('assignment', context)
