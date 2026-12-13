"""User language is the host's input. Implementations are untrusted local evidence."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_rule_excel import workbook
import work_catalog
from work_request import bind, inspect
from work_rule_audit import audit


class ChatLogic(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'process.py'
        self.source.write_text("if stock <= 913: pass\nraise RuntimeError('NEVER')", encoding='utf8')
        header = ('<row r="1"><c r="B1" t="inlineStr"><is><t>수량</t></is></c>'
                  '<c r="G1" t="inlineStr"><is><t>추가 대상</t></is></c></row>')
        rows = header + ''.join(f'<row r="{i}"><c r="B{i}"><v>900</v></c>'
                                f'<c r="G{i}"><f>IF(B{i}&lt;{n},1,0)</f></c></row>'
                                for i,n in [(2,900),(3,990)])
        (self.root/'표.xlsx').write_bytes(workbook([], special=rows))
        self.text = '1|보충|B=stock\n1|if@1,G|수량이 900개 미만이면 보충해|stock < 900'

    def cli(self, *opts):
        out = StringIO()
        with redirect_stdout(out), patch('sys.stdin',StringIO(self.text)), patch(
                'work_catalog.discover_session_roots',side_effect=AssertionError):
            code = work_catalog.main(['--logic',str(self.root), *opts])
        self.assertEqual(code,0)
        return json.loads(out.getvalue())

    def test_no_file_probe_hides_answers_and_no_execution(self):
        r=self.cli()
        self.assertEqual(r['status'],'interpret_request')
        self.assertEqual(r['inputs'][0]['branches'],{'if@1':'stock'})
        self.assertEqual(r['inputs'][0]['headers']['B'],'수량')
        for v in ('913','990','900','NEVER'):
            self.assertNotIn(v,str(r))
        self.assertEqual(len(list(self.root.iterdir())),2)

    def test_works_without_criteria_and_keeps_quotes_in_local_reports(self):
        out=self.root/'out'
        r=self.cli('--from-chat','--output',str(out))
        self.assertEqual((r['total_groups'],r['matched_groups'],r['mismatches'],r['unresolved']),(3,1,2,0))
        self.assertEqual(r['decision_summary'], '업무 1개 / 판단 기준 1개 / 코드와 수식 대조 3건')
        self.assertEqual((r['basis'],r['session_scope']),('chat_interpretation','none'))
        self.assertIn('2행 차이',r['issues'][0])
        self.assertIn('1행 차이',r['issues'][1])
        for f in out.iterdir():
            content=f.read_text(encoding='utf8')
            self.assertIn('수량이 900개 미만이면 보충해',content)
            self.assertIn('대화 요청 요약',content)
            self.assertNotIn('전체 세션',content)
            self.assertNotIn('수집 범위와 누락',content)
        self.assertFalse((self.root/'판단기준.json').exists())
        self.assertNotIn('보충해',str(r))

    def test_history_quotes_need_a_unique_human_source(self):
        view=inspect(self.root)
        row=dict(id='Rxyz',folder=1,text='수량이 900개 미만이면 보충해')
        for records in ([],[row,row],[dict(row,folder=2)]):
            cfg=bind([view],self.text,records)
            self.assertEqual(audit([self.root],cfg)[1]['unresolved'],1)
        cfg=bind([view],self.text,[row])
        self.assertIn('Rxyz',cfg[0]['rules']['D1']['origin'])

    def test_display_title_with_colon_is_not_a_path(self):
        self.text=self.text.replace('1|보충|','1|품질(가정: 불량 수 8개 이상)|')
        r=self.cli('--from-chat','--output',str(self.root/'report'))
        self.assertEqual(r['total_groups'],3)
        self.assertIn('품질(가정: 불량 수 8개 이상)',r['issues'][0])

    def test_library_function_and_binary_flag_only_for_complete_binary_input(self):
        self.source.write_text("def select(flag, n):\n    if flag == 1 or n >= 5: return True\n    return False", encoding='utf8')
        rows = ('<row r="1"><c r="B1" t="inlineStr"><is><t>중대</t></is></c>'
                '<c r="C1" t="inlineStr"><is><t>건수</t></is></c>'
                '<c r="G1" t="inlineStr"><is><t>대상</t></is></c></row>')
        rows += ''.join(f'<row r="{i}"><c r="B{i}"><v>{i-2}</v></c><c r="C{i}"><v>2</v></c>'
                        f'<c r="G{i}"><f>IF(OR(B{i}=1,C{i}&gt;=5),1,0)</f></c></row>' for i in (2,3))
        text = '1|검사|B=flag C=n\n1|if@2,G|중대 또는 5개 이상|flag or n >= 5'
        (self.root/'표.xlsx').write_bytes(workbook([],special=rows))
        view = inspect(self.root)
        self.assertEqual(view['binary_columns'],['B'])
        cfg = bind([view],text)
        reports, receipt = audit([self.root],cfg)
        self.assertTrue(reports[0]['structure']['definitions_only'])
        self.assertEqual(receipt['matched_groups'],2)
        (self.root/'표.xlsx').write_bytes(workbook([],special=rows.replace('<v>0</v>','<v>2</v>')))
        self.assertIn('review',bind([inspect(self.root)],text)[0]['rules']['D1'])

    def test_exiting_guard_limits_retry_impact_without_host_hint(self):
        self.source.write_text("def run(qty, n):\n"
                               "    target = qty >= 1\n"
                               "    trace.append((i,'D1',n,'참' if target else '거짓'))\n"
                               "    if not target: return\n"
                               "    stop = n >= 1\n"
                               "    trace.append((i,'D2',n,'참' if stop else '거짓'))\n"
                               "    if stop: return\nrun(0,0)",encoding='utf8')
        rows = '<row r="1">'+''.join(f'<c r="{c}1" t="inlineStr"><is><t>{v}</t></is></c>' for c,v in
                    [('B','수량'),('C','회차'),('G','D1 대상'),('H','D2 한도')])+'</row>'
        rows += ''.join(f'<row r="{i}"><c r="B{i}"><v>{i-2}</v></c><c r="C{i}"><v>1</v></c>'
                        f'<c r="G{i}"><f>B{i}&gt;=1</f></c><c r="H{i}"><f>C{i}&gt;=2</f></c></row>' for i in (2,3))
        (self.root/'표.xlsx').write_bytes(workbook([],special=rows))
        view = inspect(self.root)
        self.assertEqual(view['requires_true'], {'trace:D2':'trace:D1'})
        cfg = bind([view], '1|검사|B=qty C=n\n1|D1|1개 이상|qty >= 1\n1|D2|최대 2회|n >= 2')
        reports, receipt = audit([self.root],cfg)
        issue, = [c for c in reports[0]['checks'] if c['state']=='different']
        self.assertEqual((issue['impact'],issue['measured'],issue['raw_impact'],issue['raw_measured']),(1,1,2,2))
        self.source.write_text(self.source.read_text(encoding='utf8').replace('if not target: return','if not target: pass'),encoding='utf8')
        self.assertNotIn('requires_true',inspect(self.root))

    def test_threshold_mismatch_unmapped_missing_and_ambiguous(self):
        view=inspect(self.root)
        for text in (self.text.replace('stock < 900','stock <= 913'),
                     self.text.replace('if@1,G','D2'), self.text.splitlines()[0]):
            self.assertGreater(audit([self.root],bind([view],text))[1]['unresolved'],0)
        (self.root/'extra.py').write_text('pass')
        self.assertIn('review',self.cli('--probe')['inputs'][0])
        self.assertIn('branches',self.cli('--probe','--pick','1:process.py','--pick','1:표.xlsx')['inputs'][0])

    def test_new_request_precedes_stale_file_and_rejects_injection(self):
        (self.root/'판단기준.json').write_text('old data')
        self.assertEqual(self.cli('--probe')['status'],'interpret_request')
        self.assertEqual(self.cli('--from-chat','--output',str(self.root/'new'))['mismatches'],2)
        with self.assertRaises(ValueError):
            bind([inspect(self.root)],self.text.replace('수량','token'))
        with self.assertRaises(ValueError):
            inspect(self.root,['../unsafe.py'])
        cfg=bind([inspect(self.root)],self.text.replace('stock < 900','__import__("os")'))
        self.assertEqual(audit([self.root],cfg)[1]['unresolved'],1)
