"""Exercise the overview separately from the complete action and procedure records."""
import json
from pathlib import Path
from string import ascii_letters
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_catalog import Collector
from work_report import render_markdown, render_report


def call(name, uid, **args):
    block = dict(type='tool_use', name=name, id=uid, input=args)
    return dict(type='assistant', message=dict(content=[block]))


def result(uid, error):
    block = dict(type='tool_result', tool_use_id=uid, is_error=error, content='sensitive-result')
    return dict(type='user', message=dict(content=[block]))


def collect(*sessions):
    with tempfile.TemporaryDirectory() as folder:
        for index, items in enumerate(sessions):
            rows = []
            for line, item in enumerate(items):
                row = dict(type='user', message=dict(content=item)) if isinstance(item, str) else item
                rows.append(json.dumps(dict(row, sessionId=f'test-{index}', uuid=f'{index}-{line}', cwd=folder)))
            (Path(folder) / f'{index}.jsonl').write_text('\n'.join(rows) + '\n', encoding='utf8')
        collector = Collector(history=True)
        collector.add_root(folder, 'profile', sessions_only=True, provider='Claude 세션')
        return collector.history.build(collector.result())


def labels(data, key='focus_activities'):
    return {row['label']: row for row in data[key]}


class FocusActionTests(unittest.TestCase):
    def test_metadata_and_preparation_are_never_work_or_projects(self):
        data = collect(['응', '수고했어', '계속해줘', '파이썬 버전 확인해줘', '폴더 목록 확인해줘'],
                       ['/model', '/resume', '/mcp', '/help', '진행 상황 확인해줘'],
                       ['앞으로 보고서는 결론부터 작성해줘.', '교육 신청 인원은 취소 건을 제외한다.'],
                       ['/work-context-catalog 이전 업무를 분석하고 순서도를 그려줘.'])
        self.assertEqual((data['projects'], data['project_count'], data['focus_activities']), ([], 0, []))
        self.assertEqual({n['kind'] for n in data['candidates']}, {'personal-memory', 'personal-knowledge'})
        self.assertIn('이전 업무 기록 분석', labels(data, 'activities'))
        self.assertNotIn('업무 대상 미확인', render_report({'account_map': data}))

    def test_auxiliary_records_cannot_exhaust_request_or_project_limits(self):
        data = collect(['응'] * 96 + ['/compact'] * 96 + ['재고 내역을 조회해줘'],
                       *[[f'/work-context-catalog 가상{i} 검토해줘'] for i in range(31)])
        project, = data['projects']
        work, = project['works']
        self.assertEqual(project['sessions'], 1)
        self.assertEqual(work['title'], '재고 내역 조회')
        self.assertEqual(labels(data)[work['title']]['links'], [[project['id'], work['id']]])
        self.assertEqual(data['omitted'], 0)

    def test_repeated_request_together_with_a_preference_and_extra_export(self):
        data = collect(['항상 한글로 답변해줘. 월별 입고량을 집계해줘.', '월별 입고량을 다시 집계해줘.'],
                       ['주문 현황을 조회해줘', '주문 현황을 조회하고 엑셀 파일로 저장해줘.'])
        works = {w['title']: w for w in data['projects'][0]['works']}
        self.assertEqual({k: v['request_count'] for k, v in works.items()}, {'월별 입고량 집계': 2, '주문 현황 조회': 2})
        self.assertEqual(works['월별 입고량 집계']['candidates'], ['M01'])
        self.assertIn('엑셀 파일 저장', labels(works['주문 현황 조회'], 'actions'))

    def test_different_work_is_not_merged_by_a_common_deliverable(self):
        tasks = ['자재 원가 검증', '자재 원가 집계']
        data = collect(*[[task + ' 업무를 진행해줘. 조회하고 전처리, 결합 후 보고서를 작성해줘.'] for task in tasks])
        self.assertEqual({w['title'] for w in data['projects'][0]['works']}, set(tasks))

    def test_unrelated_rule_in_same_session_has_no_work_backlink(self):
        rule = '교육 신청 인원은 취소 건을 제외한다.'
        data = collect(['창고 재고를 조회해줘.', rule])
        self.assertEqual(len(data['candidates']), 1)
        work, = data['projects'][0]['works']
        self.assertEqual(work['candidates'], [])
        self.assertIn(rule, render_markdown({'account_map': data}))

    def test_saved_work_groups_preserve_separate_sources_and_unknowns(self):
        from work_report import _save_groups
        records = [(sid, {'id': str(i)}, {'target': file, 'kind': 'skill', 'operation': op})
                   for i, (sid, file, op) in enumerate([
                       ('a', 'x', 'save'), ('a', 'x', 'save'), ('b', 'x', 'save'),
                       ('a', 'y', 'save'), ('a', 'x', 'edit'), ('a', '', 'save'), ('a', '', 'save')])]
        groups = list(_save_groups(records))
        self.assertEqual(len(groups), 6)
        self.assertEqual(groups[0][-1], ['0', '1'])
        self.assertEqual([call for *_, calls in groups for call in calls], list('0123456'))

    def test_matching_case_can_replace_a_draft_but_never_a_distinct_rule_or_failure(self):
        from work_report import _brief_work
        case = (1, {'requests': ['S01:L1']})
        chart = dict(refs=['S01:L1'], steps=[{}, {}], knowledge=[{'basis': '검토 제안'}])
        self.assertTrue(_brief_work({'flows': [chart]}, case))
        self.assertFalse(_brief_work({'flows': [chart], 'actions': [{'status':'error'}]}, case))
        for change in [dict(refs=['S01:L2']), dict(omitted=1), dict(decisions=[{}]),
                       dict(knowledge=[{'basis': '해당 요청의 정의'}])]:
            self.assertFalse(_brief_work({'flows': [dict(chart, **change)]}, case))

    def test_session_commands_are_not_unknown_business_assignments(self):
        data = collect(['/compact', '/cost', '/context', '신청 현황을 조회해줘'])
        self.assertEqual(data['skills_seen'], 0)
        self.assertNotIn('업무 대상 미확인', [w['title'] for p in data['projects'] for w in p['works']])
        self.assertTrue(data['focus_activities'])

    def test_input_format_is_not_a_project_name_or_separate_deliverable(self):
        data = collect(['교육 신청 CSV를 읽고 중복 신청을 제거한 뒤 부서별 신청 인원을 집계하고 보고서를 작성해줘.'])
        self.assertEqual(set(labels(data)), {'부서별 신청 인원 집계'})
        self.assertEqual(data['projects'][0]['works'][0]['title'], '교육 신청 보고서 작성')
        self.assertIn('교육 신청 CSV 읽기', labels(data, 'activities'))
        self.assertIn('교육 신청 CSV 읽기', labels(collect(['교육 신청 CSV를 읽어줘.'])))

    def test_named_work_substeps_and_catalog_helpers_remain_in_details(self):
        job = '자재 원가 검증 업무를 진행해줘. 조회하고 전처리, 결합 후 보고서를 작성해줘.'
        audit = 'work-context-catalog 스킬로 이전 업무 기록을 찾아 Python 조건과 비교하고 순서도를 만들어줘.'
        data = collect([job], [job], [audit, call('Write', 'x', file_path='output.html')])
        focus = labels(data)
        self.assertEqual(set(focus), {'자재 원가 검증'})
        self.assertEqual((focus['자재 원가 검증']['count'], focus['자재 원가 검증']['sessions']), (2, 2))
        all_actions = labels(data, 'activities')
        self.assertTrue({'자재 원가 전처리', '자재 원가 보고서 작성', '이전 업무 기록 분석',
                         '업무 절차 시각화', 'HTML 문서 작성'} <= all_actions.keys())
        self.assertEqual(data['activity_filtered'], len(all_actions) - 1)
        self.assertEqual(data['activity_truncated'], 0)
        self.assertEqual(data['omitted'], 0)
        works = {w['id']: w for w in data['projects'][0]['works']}
        target = works[focus['자재 원가 검증']['links'][0][1]]
        self.assertEqual([w for w in works.values() if w['has_assignment']], [target])
        self.assertEqual(len(labels(target, 'actions')['자재 원가 전처리']['evidence']), 2)
        self.assertIn('sop', target)
        report = {'account_map': data}
        for text in (render_report(report), render_markdown(report)):
            summary = text.split('어떤 일을 맡겼나요?', 1)[1].split('프로젝트별 업무 지도', 1)[0]
            self.assertIn('자재 원가 검증', summary)
            self.assertNotIn('자재 원가 전처리', summary)
            self.assertNotIn('이전 업무 기록 분석', summary)
            self.assertIn('자재 원가 전처리', text)

    def test_standalone_request_survives_same_label_used_as_preparation(self):
        data = collect(['납품 내역을 조회하고 납품 내역을 검증해줘.'],
                       ['납품 내역을 조회해줘.'], ['원자재를 조회하고 거래처를 분석해줘.'])
        focus = labels(data)
        self.assertEqual(set(focus), {'납품 내역 조회', '납품 내역 검증', '원자재 조회', '거래처 분석'})
        self.assertEqual(focus['납품 내역 조회']['count'], 1)
        self.assertEqual(len(focus['납품 내역 조회']['links']), 1)
        self.assertEqual(labels(data, 'activities')['납품 내역 조회']['count'], 2)

    def test_catalog_only_does_not_fall_back_to_its_own_tasks(self):
        data = collect(['/work-context-catalog 이전 업무를 분석하고 순서도를 그려줘.'],
                       [call('Bash', 'probe', command='python /p/work-context-catalog/scripts/work_catalog.py --past')])
        self.assertTrue(data['activity_count'])
        self.assertEqual(data['focus_activities'], [])
        self.assertEqual(data['activity_filtered'], data['activity_count'])
        data = collect(['업무 절차를 시각화해줘.'])
        self.assertEqual(set(labels(data)), {'업무 절차 시각화'})

    def test_substantive_skill_and_failure_evidence_survive_generic_tool_noise(self):
        def query(error):
            return ['진행해줘', call('Skill', 'skill', skill='summary', args='창고별 입고량 집계'),
                    call('mcp__catalog__query_dataset', 'query'),
                    call('Write', 'save', file_path='output.csv'), result('skill', error)]
        data = collect(query(True), query(False))
        focus = labels(data)
        self.assertEqual(set(focus), {'창고별 입고량 집계'})
        self.assertEqual(focus['창고별 입고량 집계']['history'], {'error': 1, 'result': 1})
        self.assertIn('등록 데이터 조회', labels(data, 'activities'))
        self.assertNotIn('sensitive-result', str(data))

    def test_specific_runner_and_direct_export_are_valid_one_off_tasks(self):
        command = 'python /p/report-refresh/scripts/refresh.py old.html --changes data.csv'
        data = collect(['/report-refresh', call('Bash', 'run', command=command)],
                       ['보고서를 작성해줘.'], [call('Write', 'temp', file_path='tmp.html')])
        self.assertEqual(set(labels(data)), {'보고서 갱신', '보고서 작성'})

    def test_filter_is_applied_before_the_overview_limit(self):
        jobs = [f'품목{letter} 원가 검증 업무를 진행해줘. 조회하고 전처리, 결합 후 보고서를 작성해줘.'
                for letter in ascii_letters[:32]]
        data = collect(jobs)
        self.assertEqual(len(data['focus_activities']), 30)
        self.assertTrue(all(row['label'].endswith('원가 검증') for row in data['focus_activities']))
        self.assertEqual(data['activity_truncated'], 2)
        self.assertEqual(data['activity_filtered'], data['activity_count'] - 32)
