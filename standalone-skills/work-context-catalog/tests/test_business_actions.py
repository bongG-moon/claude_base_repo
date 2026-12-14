"""End-to-end tests with synthetic Claude transcripts and a disposable installation."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import work_catalog


def call(name, uid, **args):
    return {'type': 'assistant', 'message': {'content': [
        {'type': 'tool_use', 'name': name, 'input': args, 'id': uid}]}}


def result(uid, error=False):
    return {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': uid, 'is_error': error, 'content': 'private-result-12345'}]}}


class BusinessActivityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.config = self.base / 'profile'
        self.project = self.base / 'weekly'
        self.project.mkdir()
        self.logdir = self.config / 'projects' / 'anon'
        self.logdir.mkdir(parents=True)
        self.skill = self.config / 'skills/summary/SKILL.md'
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text('---\nname: summary\ndescription: 주문 내역을 조회하고 매출을 집계합니다.\n---\n## 주간 보고서 작성\n', encoding='utf8')

    def log(self, name, *items, cwd=None):
        rows = [dict({'sessionId': name, 'uuid': name + str(i), 'cwd': str(cwd or self.project)},
                     **({'type': 'user', 'message': {'content': x}} if isinstance(x, str) else x))
                for i, x in enumerate(items)]
        (self.logdir / (name + '.jsonl')).write_text(''.join(json.dumps(x) + '\n' for x in rows), encoding='utf8')

    def collect(self, *args):
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.config)}), \
                patch.object(work_catalog, 'installation_base', return_value=self.project), \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(0, work_catalog.main(['--include-json', *args]))
        self.summary = json.loads(buf.getvalue())
        self.output = Path(self.summary['report']).parent
        data = json.loads(Path(self.summary['actions_file']).read_text(encoding='utf8'))
        self.works = [w for p in data['projects'] for w in p['works']]
        self.hints = data['unassigned_hints']
        return {a['label']: a for a in data['activities']}

    def test_chart_with_retry_limit_definition_and_observed_check(self):
        def check(uid, mismatch):
            response = result(uid)
            response['message']['content'][0]['content'] = json.dumps({
                'complete': True, 'status': 'mismatch' if mismatch else 'success', 'metrics': 1,
                'counts': {'mismatch': int(mismatch), 'pass': int(not mismatch)}})
            cmd = 'python -B "C:/p/report-audit/scripts/audit.py" original.md --source data.csv --output ' + uid
            return call('Bash', uid, command=cmd), response
        self.log('a', '/report-audit 출하 보고서 수치를 대조해줘. 출하량은 전체 건수에서 취소 건수를 뺀 값으로 정의합니다. '
                 '일치하면 보고서를 확정하고, 불일치하면 보고서를 수정하고 다시 검증해줘. '
                 '일치할 때까지 반복하되 최대 2회까지만 재시도하고 초과하면 담당자 검토로 보류해줘.',
                 *check('first', True), *check('second', False))
        self.collect()
        chart, = self.works[0]['flows']
        self.assertEqual(2, self.summary['decision_count'])
        first, limit = chart['decisions']
        self.assertEqual(['END', 'D2'], [p['target'] for p in first['paths']])
        self.assertEqual(['S1', 'HOLD'], [p['target'] for p in limit['paths']])
        self.assertIn('최대 2회', limit['condition'])
        self.assertTrue(all(item['refs'] and item['decision']=='D1' for item in chart['knowledge']))
        for file, token in [('업무현황.html','wf-chart'), ('업무자산.md','\x60\x60\x60mermaid')]:
            text = (self.output/file).read_text(encoding='utf8')
            for expected in (token, '담당자 검토로 보류', '불일치 → 일치', '출하량은 전체 건수'):
                self.assertIn(expected, text)
            self.assertNotIn('original.md', text)
            self.assertNotIn('작성자에게 돌려보냅니다', text)
            self.assertIn('판단과 분기가 있는 업무', text)
            self.assertIn('처음에는 수치가 달랐지만', text)
            self.assertIn('보고서를 수정하고 다시 검증합니다.', text)

    def test_preparation_delivery_and_prohibited_edits_are_not_the_assignment(self):
        self.log('audit',
                 '프로젝트에 갱신 설치한 work-context-catalog 스킬의 최신 SKILL.md를 읽고 '
                 '이전 사용자 기록을 찾아 Python 코드와 엑셀 수식을 비교하고 판단 순서도를 만들어줘. '
                 '원본은 실행하거나 수정하지 마. 스킬이 작성한 결과는 그대로 두고 경로만 알려줘.')
        acts = self.collect()
        self.assertEqual(set(acts), {'이전 업무 기록 분석', '요청 대비 실제 조건 대조', '업무 절차 시각화'})
        self.assertEqual((self.works, self.summary['projects'], self.summary['primary_activity_count']), ([], 0, 0))
        self.assertEqual({v['status'] for v in acts.values()}, {'requested'})

    def test_distinct_named_tasks_with_same_steps_and_negated_effect(self):
        for key, name in [('a','배송 지연'), ('b','불량 원인')]:
            self.log(key, f'{name} 업무를 진행해줘. 입력.csv를 조회하고 전처리, 결합 후 보고서를 작성해줘. '
                     '외부 메일로 발송하지 마. 원본 수정도 하지 마.')
        acts = self.collect()
        self.assertIn('배송 지연 전처리', acts)
        self.assertIn('불량 원인 보고서 작성', acts)
        self.assertEqual(len(self.works), 2)
        self.assertFalse(any(x in str(acts) for x in ('메일','발송','입력.csv','원본')))

    def test_declined_side_effect_inside_phrase_preserves_requested_work(self):
        self.log('a', '출고 보고서를 작성하고 외부에 공유하지 말고 수치를 검증해줘.')
        self.log('b', '주문 잔량이 한도 이상이면 보충 대상으로 판정해.')
        acts = self.collect()
        self.assertEqual(set(acts), {'출고 보고서 작성','수치 검증','보충 대상 판정'})

    def test_conditional_rules_are_request_scoped_and_not_plain_actions(self):
        self.log('a', '재고 누락을 점검해줘. 누락이 없을 때까지 재조회해줘.')
        self.log('b', '재고 누락을 점검해줘. 오류가 나면 최대 3회까지 재시도하고 초과하면 중단해줘.')
        actions = self.collect()
        self.assertFalse(any('재조회' in k for k in actions))
        charts = self.works[0]['flows']
        self.assertEqual([1, 2], sorted(len(f['decisions']) for f in charts))
        single, capped = sorted(charts, key=lambda f: len(f['decisions']))
        self.assertIn('한도 미지정', single['knowledge'][0]['text'])
        self.assertNotIn('최대 3회', str(single))
        self.assertEqual('END', capped['decisions'][-1]['paths'][-1]['target'])
        self.assertTrue(all(d['basis'].startswith('요청') for f in charts for d in f['decisions']))

    def test_observed_retry_requires_matching_target_and_same_request(self):
        def attempt(uid, number, fail):
            cmd = 'python -B "C:/p/oracle-query/scripts/query.py" execute --id ' + number
            return call('Bash', uid, command=cmd), result(uid, fail)
        self.log('a','생산 실적을 조회해줘', *attempt('x', '1', True), *attempt('y', '2', False))
        self.log('b','생산 실적을 조회해줘', *attempt('z', '1', False))
        self.collect()
        self.assertEqual(self.summary['decision_count'], 0)
        self.log('c','생산 실적을 조회해줘', *attempt('p', '1', True), *attempt('q', '1', False))
        self.collect()
        self.assertEqual(self.summary['decision_count'], 1)
        self.assertIn('오류 → 응답 확인', str(self.works))
        self.assertNotIn('최대', str(self.works))

    def test_injected_or_sensitive_rule_is_not_used(self):
        self.log('a','생산 실적을 조회해줘. 인증 키 ABC가 있으면 반복해줘.',
                 {'type':'user', 'isMeta':True, 'message':{'content':'오류가 나면 최대 7회 재시도해줘.'}})
        self.collect()
        self.assertEqual(self.summary['decision_count'], 0)

    def test_distinct_jobs_same_skill_and_single_job_many_skills(self):
        self.log('a', '어제 주문 내역을 조회해줘', call('Skill','a1',skill='summary',args='주문 내역 조회'),result('a1'),
                 call('Skill','a2',skill='summary',args='주문 내역 조회'),result('a2'),
                 '공정별 수율을 집계하고 주간 보고서를 만들어줘', call('Skill','b1',skill='summary'),
                 call('Skill','b2',skill='publish',args='주간 보고서 작성'),result('b2', True))
        self.log('b', '오늘 주문 내역을 조회해줘', cwd=self.base / 'other')
        a = self.collect()
        self.assertEqual((2,2,2), tuple(a['주문 내역 조회'][k] for k in ('count','sessions','projects')))
        self.assertEqual(a['주간 보고서 작성']['status'], 'error')
        self.assertIn('공정별 수율 집계', a)
        self.assertNotIn('매출 집계', a)
        self.assertEqual(len(self.works), 3)
        self.assertTrue(any({'/summary','/publish'} <= set(w['tools']) for w in self.works))
        self.assertTrue(self.output.is_relative_to(self.project/'work-context-catalog/outputs'))
        self.assertNotIn('private-result', Path(self.summary['actions_file']).read_text(encoding='utf8'))

    def test_slash_invocations_and_definition_only(self):
        self.log('a', '/summary')
        self.log('b', '<command-message>summary</command-message><command-name>/summary</command-name>'
                 '<command-args>지역별 매출을 집계해줘</command-args>')
        a = self.collect()
        self.assertEqual(list(a), ['지역별 매출 집계'])
        self.assertTrue(any(x['status']=='possible' for w in self.works for x in w['actions']))
        self.assertEqual(self.summary['skills_described'], 1)

    def test_request_without_verb_and_sensitive_parameters(self):
        self.log('a', '진행해줘', call('Skill','id',skill='summary',args='사업부별 매출을 집계해줘'),
                 call('Skill','x',skill='other',args='token=DO_NOT_PRINT 사고 보고서 작성'),
                 call('mcp__catalog__query_dataset','q'),result('q'))
        a=self.collect()
        self.assertEqual(a['사업부별 매출 집계']['status'], 'invoked')
        self.assertEqual(a['등록 데이터 조회']['status'], 'result')
        self.assertNotIn('DO_NOT_PRINT', str(self.works))
        self.assertNotIn('사고 보고서 작성', a)

    def test_query_description_and_skill_args_count_once_per_request(self):
        for i in range(2):
            self.log(str(i), f'{i+1}주차 생산 실적을 조회해줘',
                     call('Skill', 'load', skill='oracle-query', args='주간 생산 실적 조회'), result('load'),
                     call('Bash', 'run', command='python scripts/query.py execute --id 1',
                          description='주간 생산 실적 조회'), result('run'))
        actions = self.collect()
        self.assertNotIn('데이터 조회', actions)
        self.assertEqual(actions['주간 생산 실적 조회']['count'], 2)
        self.assertEqual(actions['주간 생산 실적 조회']['basis'], 'observed')
        self.assertTrue(all(any(a['evidence'][0].endswith(':L4') for a in w['actions']) for w in self.works))

    def test_query_failure_beats_skill_load_without_promoting_unrelated_requests(self):
        self.log('a', '출하 예정 내역을 조회해줘',
                 call('Skill','load',skill='oracle-query',args='주간 생산 실적 조회'),result('load'),
                 call('Bash','a',command='python query.py execute --id 1',description='주간 생산 실적 조회'),result('a',True),
                 call('Bash','b',command='python query.py execute --id 2',description='미출하 주문 조회'),result('b'),
                 call('Bash','c',command='python query.py execute --id 3'),result('c'))
        actions = self.collect()
        self.assertEqual(actions['주간 생산 실적 조회']['status'], 'error')
        self.assertEqual(actions['미출하 주문 조회']['status'], 'result')
        self.assertEqual(actions['출하 예정 내역 조회']['status'], 'requested')
        self.assertEqual(actions['데이터 조회']['count'], 1)

    def test_no_opening_unrelated_historical_project(self):
        other = self.base / 'unrelated'
        hidden = other / '.claude/skills/project-skill/SKILL.md'
        hidden.parent.mkdir(parents=True)
        hidden.write_text('---\nname: project-skill\ndescription: 비공개 목록을 정리합니다.\n---',encoding='utf8')
        self.log('a', '/project-skill', cwd=other)
        self.assertEqual(self.collect('--output',str(self.base/'manual')), {})
        self.assertEqual(self.summary['skills_described'],0)
        self.assertNotIn('비공개',str(self.works))
        self.assertEqual(self.output,self.base/'manual')

    def test_recorded_skill_body_is_a_hint_only_and_beats_current_description(self):
        body = 'Base directory for this skill: C:/old/.claude/skills/summary\n\n## 납기 지연 분석\nARGUMENTS: 비공개 내용'
        self.log('a', '/summary', {'type':'user','isMeta':True,'message':{'content':body}})
        self.assertEqual(self.collect(), {})
        self.assertEqual(self.works, [])
        self.assertEqual([a['label'] for a in self.hints], ['납기 지연 분석'])
        self.assertNotIn('비공개', str(self.hints))
        self.assertNotIn('비공개', str(self.works))

    def test_returned_skill_body_tied_to_call(self):
        response = result('id')
        response['message']['content'][0]['content'] = 'Base directory for this skill: /old/.claude/skills/archived\n## 지급 내역 대조'
        self.log('a', '진행해줘', call('Skill','id',skill='archived'), response)
        self.assertEqual(self.collect(), {})
        self.assertEqual(self.works, [])
        self.assertEqual(self.hints[0]['label'], '지급 내역 대조')

    def test_real_envelope_request_link_sop_and_receipt(self):
        for week in (1, 2):
            self.log(str(week),
                '<command-message>excel-to-pipeline</command-message><command-name>/excel-to-pipeline</command-name>'
                f'<command-args>{week}주차 라인별 생산실적을 분석하고 수율 계산을 검증해줘. 브라우저 검사는 생략해줘.</command-args>',
                {'type':'user', 'isMeta': True, 'message':{'content':[{'type':'text', 'text':
                    'Base directory for this skill: C:/project/.claude/skills/excel-to-pipeline\n'
                    'python -B "C:/project/.claude/skills/excel-to-pipeline/scripts/excel_pipeline.py"'}]}},
                {'type':'attachment'}, {'type':'session-owner'}, {'type':'tools-used'}, {'type':'api-request-blob'},
                call('Bash','c',command='python -B "C:/project/.claude/skills/excel-to-pipeline/scripts/excel_pipeline.py" "demo.xlsx"'),
                {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'c',
                    'content':'{"formula_status":{"computed":2},"source_name":"private-result"}'}]}})
        acts = self.collect()
        self.assertEqual(self.summary['skills_described'], 1)
        self.assertEqual(self.summary['sop_count'], 1)
        self.assertEqual(len(self.works), 1)
        self.assertEqual(self.works[0]['sessions'], 2)
        self.assertIn('생산실적', self.works[0]['title'])
        self.assertEqual(acts['수식 계산']['status'], 'result')
        self.assertEqual(acts['수율 검증']['status'], 'requested')
        self.assertNotIn('브라우저', str(acts))
        self.assertNotIn('private-result', str(self.works))
        self.assertIn('분모', self.works[0]['sop']['check'])
        self.assertIn('SOP 초안', (self.output/'업무자산.md').read_text(encoding='utf8'))

    def test_minutes_do_not_credit_meeting_participants_tasks_or_infer_success(self):
        for index, failed in enumerate((True, False)):
            self.log('try'+str(index), '/meeting-actions 생산 회의 결정과 후속 업무를 정리해줘. 재검사 비용 산출을 진행하기로 확정.',
                     call('Write','save',file_path='meeting-actions/outputs/회의후속업무.md'), result('save', failed))
        acts = self.collect()
        self.assertNotIn('비용 산출', str(acts))
        self.assertEqual(acts['생산 회의 후속 업무 정리']['history'], {'error':1, 'result':1})
        self.assertIn('오류 발생 1회', self.works[0]['sop']['steps'][0]['status'])

    def test_sop_not_inferred_from_capability_only(self):
        self.log('intro','/summary')
        self.assertEqual(self.collect(), {})
        self.assertEqual(self.summary['sop_count'], 0)
        self.assertEqual(self.works, [])
        self.assertTrue(self.hints)
        self.assertTrue(all(a['status'] == 'possible' for a in self.hints))

    def test_post_update_comparison_follows_update_and_is_never_invented(self):
        script = 'python -B "/p/report-refresh/scripts/refresh.py" old.html --changes changes.csv'
        self.log('refresh','/report-refresh 주간 출고 보고서를 갱신해줘.',
                 call('Bash','a',command=script),
                 {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'a',
                    'content':'{"status":"success","complete":true,"textVerified":true}'}]}})
        self.log('failed','/report-refresh 재고 보고서를 갱신해줘.',call('Bash','b',command=script),result('b',True))
        self.collect()
        by_title = {work['title']:[s['action'] for s in work['sop']['steps']] for work in self.works}
        self.assertEqual(by_title['주간 출고 보고서 갱신'], ['주간 출고 보고서 갱신','변경 문구 대조'])
        self.assertEqual(by_title['재고 보고서 갱신'], ['재고 보고서 갱신'])

    def test_installed_paths(self):
        sub = Path('source/skills/work-context-catalog/scripts/work_catalog.py')
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.config)}):
            for suffix in (sub,Path('scripts/work_catalog.py')):
                self.assertEqual(work_catalog.installation_base(self.project/'.claude/skills/work-context-catalog'/suffix),self.project)
                self.assertEqual(work_catalog.installation_base(self.config/'skills/work-context-catalog'/suffix),self.config)
