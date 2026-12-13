"""Cross-task discovery using only temporary synthetic project logs."""
import hashlib
import base64
import re
from contextlib import chdir, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_history_links import discover
from work_request_history import _key, requests_for
import work_catalog


class HistoryLinkTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.project = self.base/'시험'
        self.project.mkdir()
        self.profile = self.base/'profile'
        self.sid = '0abc1234-0123-4567-89ab-cdef01234567'
        self.log = self.profile/'projects'/_key(self.project)/(self.sid+'.jsonl')
        self.log.parent.mkdir(parents=True)

    def append(self, content, role='user', **fields):
        row = dict(type=role, cwd=str(self.project), sessionId=self.sid,
                   message={'role':role, 'content':content})
        row.update(fields)
        with self.log.open('a',encoding='utf8') as fp:
            fp.write(json.dumps(row,ensure_ascii=False)+'\n')

    def tool(self, name, path, **kwargs):
        self.append([dict(type='tool_use', name=name, input=dict(file_path=str(path), **kwargs))],
                    role='assistant')

    def file(self, rel):
        p = self.project/rel
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(b'raise AssertionError()')
        return p

    def groups(self):
        return discover(self.project, self.profile)['groups']

    def cli(self, *flags, lines=''):
        out = StringIO()
        with chdir(self.project), patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.profile)), \
                patch('sys.stdin', StringIO(lines)), redirect_stdout(out):
            self.assertEqual(work_catalog.main(['--past', *flags]), 0)
        return json.loads(out.getvalue())

    def test_new_task_two_sessions_no_criteria_and_no_cross_binding(self):
        for n, count in enumerate([10, 20]):
            if n:
                self.sid = '12345678-1234-1234-1234-123456789abc'
                self.log = self.log.with_name(self.sid+'.jsonl')
            f = self.file(f'처리{n}/판정.py')
            f.write_text(f'if qty >= {count+n}: pass\nraise AssertionError()',encoding='utf8')
            self.append(f'수량이 {count}개 이상이면 보충해.')
            self.tool('Write', f, content=f.read_text(encoding='utf8'))
        r = self.cli()
        self.assertEqual(len(r['inputs']), 2)
        self.assertNotIn('21', str([g['branches'] for g in r['inputs']]))
        lines = []
        for v in r['inputs']:
            i = v['input']
            count = 10 if v['folder']=='처리0' else 20
            lines.extend([f'{i}|재고|-', f'{i}|if@1|수량이 {count}개 이상|qty >= {count}'])
        report = self.cli(*r['next'].split()[1:], lines='\n'.join(lines))
        self.assertEqual((report['linked_inputs'],report['mismatches'],report['matched_groups']), (2,1,1))
        self.assertEqual(report['basis'],'project_user_quotes')
        self.assertEqual(report['decision_summary'], '업무 2개 / 판단 기준 2개 / 코드와 수식 대조 2건')
        md = Path(report['markdown']).read_text(encoding='utf8')
        self.assertIn('기록의 작성 내용과 일치', md)
        self.assertIn(self.sid[:8]+':L1', md)
        self.assertEqual(set(p.suffix for p in Path(report['report']).parent.iterdir()), {'.md','.html'})
        mixed = self.cli(*r['next'].split()[1:], lines='\n'.join(lines).replace('10개','20개').replace('>= 10','>= 20'))
        self.assertEqual(mixed['unresolved'],1)
        f.write_text('if qty >= 15: pass',encoding='utf8')
        with self.assertRaises(SystemExit), patch('sys.stderr',StringIO()):
            self.cli(*r['next'].split()[1:], lines='\n'.join(lines))
        self.assertEqual(self.cli(*self.cli()['next'].split()[1:], lines='\n'.join(lines))['history_warnings'],
                         ['작성 기록과 다른 현재 파일이 있습니다.'])

    def test_no_links_or_history_opt_out(self):
        self.append('내가 사용한 업무를 분석해줘.')
        self.assertEqual(self.cli()['status'], 'needs_input')
        for flag in ['--no-sessions','--no-auto-sessions']:
            with self.assertRaises(SystemExit), patch('sys.stderr',StringIO()):
                self.cli(flag)
        with patch('work_catalog.discover_session_roots'):
            result = self.cli('--with-map')
        self.assertEqual(result['linked_inputs'],0)
        self.assertTrue(Path(result['report']).is_file())

    def test_combined_map_contains_provenance(self):
        self.append('수량이 5개 이상이면 보충해.')
        self.tool('Read',self.file('재고/확인.py'))
        r = self.cli('--with-map')
        self.assertIn('--with-map',r['next'])
        with patch('work_catalog.discover_session_roots'):
            result = self.cli(*r['next'].split()[1:],lines='1|보충|-\n1|if@1|수량이 5개 이상|qty >= 5')
        self.assertEqual(result['unresolved'],1)
        self.assertIn('history_status',result)
        for key in ['markdown','report']:
            self.assertIn('당시 버전 미확인',Path(result[key]).read_text(encoding='utf8'))

    def test_closed_trial_in_both_exports_and_not_a_final_rule(self):
        f = self.file('재고/확인.py')
        f.write_text('if qty >= 5: pass', encoding='utf8')
        self.append('재고 폴더에서 수량이 5개 이상이면 보충해.')
        self.append('가정 하나만 바꿔서 수량이 8개 이상이면? 나머지는 유지해.')
        self.append('이제 가정은 종료하고 원래 기준으로 돌아가자. 내부 메모는 생략해.')
        r = self.cli()
        def run(n):
            return self.cli(*r['next'].split()[1:], lines=f'1|보충|-\n1|if@1|수량이 {n}개 이상|qty >= {n}')
        current = run(5)
        self.assertEqual(current['matched_groups'], 1)
        self.assertIn('assumption_history', current)
        md = Path(current['markdown']).read_bytes()
        html = Path(current['report']).read_text(encoding='utf8')
        for text in [md.decode(), html]:
            self.assertIn(current['decision_summary'], text)
            self.assertIn('임시 가정과 최종 기준', text)
            self.assertIn('수량이 8개 이상이면', text)
            self.assertIn('원래 기준으로 돌아가자', text)
            self.assertNotIn('내부 메모', text)
        embedded = re.search(r'id="download-markdown"[^>]+base64,([^"]+)', html)
        self.assertEqual(base64.b64decode(embedded[1]), md)
        self.assertEqual(run(8)['unresolved'], 1)

    def test_followup_paths_and_hypothetical_reset(self):
        folders = ['재고/자재','재고/제품','재고/부품']
        for folder in folders:
            self.file(folder+'/정리.py')
            self.file(folder+'/분석.xlsx')
        self.file('재고/미지정/제외.py')
        self.append('다른 업무의 기한은 9일 이상이야.')
        self.append('재고 폴더 세 업무의 자재는 2일 이하, 제품은 3일 이하, 부품은 4일 이하면 보충해.')
        self.append('방금 말한 기준으로 재고/자재, 재고/제품, 재고/부품에 있는 코드를 work-context-catalog로 대조해줘.')
        self.append('가정 하나만 바꿔서 자재가 8일 이하라면? 재고/자재 폴더만 work-context-catalog로 확인해.')
        self.append('이제 가정은 종료하고 원래 기준으로 돌아가자.')
        groups = self.groups()
        self.assertEqual([g['folder'] for g in groups], folders)
        self.assertEqual([len(g['requests']) for g in groups],[3,2,2])
        self.assertEqual(groups[0]['requests'][0]['source'],self.sid[:8]+':L2')
        self.assertNotIn('9일',str(groups))
        self.assertEqual(groups, self.groups())
        recent = requests_for(self.project,[],profile=self.profile)
        self.assertIn(groups[0]['requests'][0]['id'],[r['id'] for r in recent])

    def test_write_read_correction_and_hash(self):
        path = self.file('재고/처리.py')
        self.file('재고/무관.py')
        self.append('부품 부족량이 10개 이상이면 보충해.')
        self.tool('Write',path,content='sample\r\n')
        self.append([{'type':'tool_result','content':'합성 결과'}])
        self.tool('Read',self.file('재고/판정.xlsx'))
        self.append('부족량은 5개 이상으로 변경해줘.')
        group, = self.groups()
        self.assertEqual((group['python'],group['excel']),('처리.py','판정.xlsx'))
        self.assertEqual(group['written_sha256'], {'처리.py':hashlib.sha256(b'sample\n').hexdigest()})
        self.assertNotIn('sample',str(group))
        self.assertEqual(len(group['requests']),2)
        self.tool('Edit',path,new_string='수정')
        self.assertFalse(self.groups()[0]['written_sha256'])

    def test_ax_attachment_only_within_project(self):
        files = [str(self.file('요약.xlsx')),str(self.base/'외부.py')]
        (self.base/'외부.py').write_text('')
        self.append('납기가 1일 이하면 표시해.\n\n사용자가 선택한 원본 파일 경로(JSON):\n'+json.dumps(files))
        group, = self.groups()
        self.assertEqual((group['folder'],group['excel'],group['python']),('.','요약.xlsx',''))
        self.assertNotIn('외부.py',str(group))
        self.assertNotIn(str(self.base),str(group))

    def test_no_foreign_untrusted_stale_or_unrelated_sources(self):
        self.file('분석.py')
        rule = '5개 이상이면 분석.py에 표시해.'
        for flags in ({'isSynthetic':True},{'isMeta':True},{'isSidechain':True},
                      {'cwd':str(self.base/'실험')},{'sessionId':'bad'},{'role':'assistant'}):
            self.append(rule,**flags)
        self.append('토큰 secret=sample '+rule)
        self.append('> '+rule)
        self.append('이전 업무에서 5개 이하일 때 보류해.')
        self.append('인사말을 만들어줘.')
        self.tool('Write',self.project/'분석.py')
        self.append('납기가 2일 이상일 때 보류해.')
        self.tool('Write',self.file('outputs/이전.py'))
        self.tool('Read',self.file('.claude/내부.py'))
        self.tool('Write',self.file('하위/../외부.py'))
        self.append([dict(type='tool_use',name='Bash',input={'command':'python 분석.py'})],role='assistant')
        self.assertEqual(self.groups(),[])

    def test_ambiguous_folder_does_not_choose_first(self):
        self.file('대상/a.py')
        self.file('대상/b.py')
        self.append('대상 폴더에는 10건 이상이면 보충하는 규칙을 구현해줘.')
        self.assertEqual(self.groups(),[])
        self.assertTrue(discover(self.project,self.profile)['warnings'])

    def test_folder_and_bare_names_with_only_one_write(self):
        self.append('업무 폴더에 계산.py와 기준.xlsx를 만들고 10개 이상인 항목을 확인해줘.')
        code = self.file('업무/계산.py')
        self.file('업무/기준.xlsx')
        self.file('업무/무관.xlsx')
        self.tool('Write',code,content='pass')
        group, = self.groups()
        self.assertEqual((group['python'],group['excel']), ('계산.py','기준.xlsx'))
