"""Combined history and logic reports stay in the chosen project. Synthetic data only."""
from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import work_catalog
from work_request_history import _key


class ProjectMapCLI(unittest.TestCase):
    mode = ('--past', '--with-map', '--session-scope', 'project')
    sid = 'a1b2c3d4-1234-4567-89ab-cdef01234567'
    question = '출고 폴더에서 수량이 5개 이상이면 보충해.'
    lines = '1|출고|-\n1|if@1|수량이 5개 이상|qty >= 5'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / '업무'
        self.profile = Path(folder.name) / 'profile'
        self.logs = self.profile / 'projects' / _key(self.project)
        self.logs.mkdir(parents=True)
        self.case = self.project / '출고'
        self.case.mkdir(parents=True)
        (self.case / '확인.py').write_text('if qty >= 6: pass\nraise RuntimeError()', encoding='utf8')
        self.log(self.logs, self.sid, self.question, self.project)

    def log(self, folder, sid, text, cwd):
        folder.mkdir(parents=True, exist_ok=True)
        line = dict(type='user', sessionId=sid, cwd=str(cwd), message=dict(role='user',content=text))
        (folder / (sid + '.jsonl')).write_text(json.dumps(line, ensure_ascii=False)+'\n', encoding='utf8')

    def make_case(self, folder):
        folder.mkdir(exist_ok=True)
        (folder/'업무서.md').write_text("""# 출고 확인
## 업무 단계
S1. 수량 확인
## 판단 기준
| 판단 ID | 직전 단계 | 조건 | 참일 때 | 거짓일 때 | 참 이동 | 거짓 이동 |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | S1 | 수량이 5개 이상인가요? | 보충 | 검토 | END | HOLD |
""", encoding='utf8')
        (folder/'result.csv').write_text('id,group,status,rounds,value\nA1,A,보충,0,5\n', encoding='utf8')
        (folder/'trace.csv').write_text('id,decision,round,answer\nA1,D1,0,참\n', encoding='utf8')

    def run_cli(self, *flags):
        buf = StringIO()
        with chdir(self.project), patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.profile)), \
                patch.object(work_catalog, 'write_products', wraps=work_catalog.write_products) as publish, \
                redirect_stdout(buf), patch('sys.stdin',StringIO(self.lines)):
            self.assertEqual(work_catalog.main(list(flags)),0)
        self.data = publish.call_args.args[2]['account_map'] if publish.called else None
        return json.loads(buf.getvalue())

    def test_short_project_path_and_local_receipt(self):
        log = self.logs/(self.sid+'.jsonl')
        with log.open('a', encoding='utf8') as f:
            f.write(json.dumps(dict(type='api-request-route', sessionId=self.sid,
                                    provider='internal', credential='not-in-output'))+'\n')
        probe = self.run_cli('--project')
        self.assertTrue(probe['next'].startswith('--project --from-chat --snapshot '))
        with patch.object(work_catalog,'render_markdown',wraps=work_catalog.render_markdown) as build:
            output = self.run_cli(*probe['next'].split())
            self.assertEqual(build.call_count,1)
        self.assertEqual(output['warning_categories'],0)
        self.assertIn('대조',output['sections'])
        self.assertEqual(output['session_scope'],'project')
        self.assertEqual(output['knowledge_note_candidates'],1)
        note = self.data['candidates'][0]
        self.assertEqual((note['topic'],note['evidence'],note['status']),('출고',['S01:L1'],'draft'))
        self.assertIn('구현 차이',note['detail_context'])
        self.assertNotIn('not-in-output',Path(output['markdown']).read_text(encoding='utf8'))
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            self.run_cli('--project','--session-scope','account')

    def test_both_steps_in_project_only_with_evidence(self):
        self.make_case(self.case)
        self.make_case(self.project/'다른자료')
        sid = '76543210-1234-4567-89ab-cdef01234567'
        self.log(self.logs.parent/'unrelated',sid,'다른 프로젝트의 생산 실적 조회',self.project)
        self.log(self.logs/'subagents',sid,'하위 작업자 파일',self.project)
        self.log(self.project/'테스트기록',sid,'임의로 저장한 샘플',self.project)
        self.log(self.logs,sid,'같은 프로젝트 키를 쓰는 다른 폴더',self.project.parent/'외부')
        scan, opened = os.scandir, []
        def observed(path):
            opened.append(Path(path))
            return scan(path)
        with patch('os.scandir', side_effect=observed):
            probe = self.run_cli(*self.mode,'--case','출고','--case','다른자료')
            self.assertIn('--session-scope project',probe['next'])
            self.assertIn('--case 출고 --case 다른자료',probe['next'])
            output = self.run_cli(*probe['next'].split())
        self.assertNotIn(self.logs.parent, opened)
        self.assertNotIn(self.logs.parent/'unrelated',opened)
        self.assertNotIn(self.project/'테스트기록',opened)
        self.assertEqual((output['session_scope'],output['observed_sessions']),('project',1))
        self.assertEqual((output['linked_inputs'],output['case_count'],output['mismatches']),(1,2,1))
        self.assertEqual(self.data['history_aliases'],{self.sid[:8]:'S01'})
        self.assertEqual(self.data['cases'][0]['logic_input'],1)
        self.assertNotIn('logic_input',self.data['cases'][1])
        for key in ('report','markdown'):
            doc = Path(output[key]).read_text(encoding='utf8')
            self.assertIn('수량이 5개 이상', doc)
            self.assertIn('출고 확인', doc)
            self.assertNotIn('다른 프로젝트의 생산 실적',doc)
            self.assertNotIn(self.sid,doc)

    def test_rejects_external_or_unsafe_cases_before_probe(self):
        for name in ('../profile', str(self.case),'.claude','잘못된;명령','출고/../출고','work-context-catalog/outputs'):
            with self.subTest(name=name), self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                self.run_cli(*self.mode,'--case',name)
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            self.run_cli('--past','--with-map','--case','출고')

    def test_missing_logs_never_widens_to_account(self):
        other = self.logs.with_name('unrelated')
        self.logs.rename(other)
        output = self.run_cli(*self.mode)
        self.assertEqual(output['history_status'],'empty')
        self.assertEqual(output['linked_inputs'],0)

    def test_colliding_prefix_has_no_alias(self):
        self.log(self.logs, self.sid.replace('1234-','3456-'), '자재 출고 상황을 알려줘.', self.project)
        probe = self.run_cli(*self.mode)
        output = self.run_cli(*probe['next'].split())
        self.assertEqual(output['observed_sessions'],2)
        self.assertEqual(self.data['history_aliases'],{})

    def test_snapshot_rejects_second_step_scope_widening(self):
        probe = self.run_cli(*self.mode)
        wider = probe['next'].replace('--session-scope project ', '')
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()), \
                patch('work_catalog.discover_session_roots',side_effect=AssertionError):
            self.run_cli(*wider.split())

    def test_mixed_cwd_cannot_supply_map_evidence(self):
        sid = '76543210-1234-4567-89ab-cdef01234567'
        self.log(self.logs, sid, '출고 이력 조회', self.project)
        extra = dict(type='user', sessionId=sid, cwd=str(self.project.parent),
                     message=dict(role='user', content='다른 업무 폴더 기록'))
        with (self.logs/(sid+'.jsonl')).open('a', encoding='utf8') as out:
            out.write(json.dumps(extra, ensure_ascii=False)+'\n')
        output = self.run_cli(*self.run_cli(*self.mode)['next'].split())
        self.assertEqual(output['observed_sessions'],1)
        self.assertEqual(self.data['history_aliases'],{self.sid[:8]:'S01'})

    def test_logic_and_case_correspond_by_folder_not_position(self):
        self.make_case(self.case)
        self.make_case(self.project/'다른자료')
        self.run_cli('--logic','출고','--from-chat','--case','다른자료','--case','출고')
        self.assertNotIn('logic_input',self.data['cases'][0])
        self.assertEqual(self.data['cases'][1]['logic_input'],1)
