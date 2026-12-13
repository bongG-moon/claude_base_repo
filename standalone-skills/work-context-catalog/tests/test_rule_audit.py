"""Independent business predicates, individual Excel overrides and concise output."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_rule_excel import workbook
from work_rule_audit import audit
from work_predicate import compare, parse, changed
import work_catalog


class LogicTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = {'title':'가상 품질', 'sheet':'품질', 'first':2, 'last':4,
                       'fields':{'C':'days'}, 'rules':{'D2':{'expect':'days ≤ 2','python':'ready','excel':'G'}}}
        (self.root / 'analysis.py').write_text("raise_if_run = 1\nready = days < 2\nif ready:\n    pass\nraise RuntimeError()\n")
        (self.root / '검증.xlsx').write_bytes(workbook(['C2<=2','C3<2','C4<=2']))

    def configure(self):
        (self.root/'판단기준.json').write_text(json.dumps(self.config),encoding='utf8')

    def test_cli_does_not_execute_or_discover_profiles(self):
        self.configure()
        out = self.root/'output'
        text = StringIO()
        with redirect_stdout(text):
            rc = work_catalog.main(['--logic', str(self.root), '--output', str(out)])
        receipt = json.loads(text.getvalue())
        self.assertEqual((rc, receipt['observed_sessions'], receipt['logic_status']), (0,0,'review_required'))
        self.assertEqual((receipt['mismatches'],receipt['matched_groups'],receipt['formula_cells']),(2,1,3))
        self.assertEqual((receipt['total_groups'], receipt['session_scope']), (3, 'none'))
        self.assertIn('[입력1]', receipt['issues'][0])
        self.assertEqual(receipt['saved_bytes'], {k:(out/n).stat().st_size for k,n in
                                                  (('html','업무현황.html'),('md','업무자산.md'))})
        self.assertLess(len(text.getvalue()),1600)
        for name in ['업무현황.html','업무자산.md']:
            body = (out/name).read_text(encoding='utf8')
            for token in ('analysis.py 2행','품질!G3','요청 조건','구현 조건'):
                self.assertIn(token, body)
            self.assertNotIn('12345678', body)

    def test_only_program_and_no_eval(self):
        self.config['rules']['D2'].pop('excel')
        self.config['rules']['D2']['expect']='2 > days'
        self.configure()
        self.assertEqual(audit([self.root])[1]['logic_status'],'matched')
        self.config['rules']['D2']['expect']="open('secrets')"
        self.configure()
        result = audit([self.root])[1]
        self.assertEqual(result['unresolved'],1)
        self.assertNotIn('secrets',str(result))

    def test_local_predicate_and_formula_evidence_bound_to_correct_group(self):
        (self.root / 'analysis.py').write_text('감사 = days< 2  # internal\nif 감사: pass', encoding='utf8')
        self.config['rules']['D2']['python'] = '감사'
        self.config['fields']['F'] = 'other'
        (self.root/'검증.xlsx').write_bytes(workbook(['IF($C2<=2,1,0)', '=IF(C3<2,1,0)', 'C4<=2']))
        self.configure()
        reports, receipt = audit([self.root])
        code, valid, changed = reports[0]['checks']
        self.assertEqual((code['source_location'],code['source_text']), ('analysis.py 1행','days< 2'))
        self.assertEqual(valid['count'], 2)
        self.assertEqual((valid['source_location'],valid['source_text']),
                         ('검증.xlsx / 품질!G2', '=IF($C2<=2,1,0)'))
        self.assertEqual((changed['source_location'],changed['source_text']),
                         ('검증.xlsx / 품질!G3', '=IF(C3<2,1,0)'))
        for item in reports[0]['checks']:
            self.assertEqual(item['fields'], {'C': 'days'})
        self.assertNotIn('internal', str(reports))
        self.assertNotIn('12345678', str(reports))
        self.assertNotIn('source_text', str(receipt))
        self.assertNotIn('=IF(', str(receipt))

    def test_unsafe_expressions_and_unavailable_links_have_no_source(self):
        (self.root / 'analysis.py').write_text('ready = days == "PRIVATE"\nif ready: pass')
        (self.root / '검증.xlsx').write_bytes(workbook(['INDIRECT("PRIVATE")', 'C3="PRIVATE"', 'C4="123456"']))
        self.configure()
        reports, receipt = audit([self.root])
        self.assertTrue(all(c['state']=='unknown' and 'source_text' not in c for c in reports[0]['checks']))
        self.assertNotIn('PRIVATE', str((reports,receipt)))
        self.assertNotIn('123456', str((reports,receipt)))

    def test_bare_flag_is_source_only_and_context_survives(self):
        (self.root / 'analysis.py').write_text('if ready: pass')
        self.config.update(program='analysis.py', decision_context={'D2':{'decision':'재고'}})
        self.config['rules']['D2'] = {'expect':'ready == 1','python':'if@1'}
        reports, receipt = audit([self.root], [self.config])
        check, = reports[0]['checks']
        self.assertEqual((check['source_text'], check['state']), ('ready','unknown'))
        self.assertEqual(reports[0]['decision_context'], self.config['decision_context'])
        self.assertNotIn('decision_context', str(receipt))

    def test_bad_mapping_or_invalid_predicate(self):
        self.config['program'] = '../analysis.py'
        self.configure()
        self.assertEqual(audit([self.root])[1]['unresolved'], 1)
        self.config['program']='analysis.py'
        self.config['rules']['D2']['line']=8
        self.configure()
        self.assertEqual(audit([self.root])[1]['unresolved'], 1)
        self.config['rules']['D2'].pop('line')
        self.config['rules']['D2']['python']='missing'
        self.configure()
        self.assertEqual(audit([self.root])[1]['unresolved'], 1)

    def test_bool_grouping_and_integer_boundary(self):
        def expr(value):
            return parse(value,request=True)[0]
        a=expr("value > 0 이면서 (days ≤ 2 또는 pri = 'H')")
        b=expr("('H' == pri or 2 >= days) and 0 < value")
        self.assertEqual(compare(a,b)[0],'match')
        self.assertEqual(compare(a,expr("value > 0 and days <= 2 or pri == 'H'"))[0],'different')
        self.assertEqual(compare(a,expr("value > 0 and (days < 3 or pri == 'H')"))[0],'unknown')
        self.assertIsNone(changed(expr('n>=2'),expr('n>=1'),{'n':1,'value':0},expr('value>0')))
        self.assertTrue(changed(expr('n>=2'),expr('n>=1'),{'n':1,'value':1},expr('value>0')))
        self.assertIsNone(changed(a,b,{}))

    def test_excel_only_grouping_and_receipt_limit(self):
        self.config['rules']['D2'].pop('python')
        self.config['last']=21
        (self.root/'검증.xlsx').write_bytes(workbook([f'C{i}<{i}' for i in range(2,22)]))
        self.configure()
        _,r = audit([self.root])
        self.assertEqual((len(r['issues']),r['omitted_issues']),(6,14))
        self.assertLess(len(json.dumps(r,ensure_ascii=False)),1200)

    def test_code_comparison_respects_excel_semantics(self):
        a, b = (parse(f"pri == '{code}'")[0] for code in 'Hh')
        self.assertEqual(compare(a,b,excel=True)[0],'unknown')
        self.assertFalse(changed(a,b,{'pri':'H'},excel=True))
        self.assertEqual(compare(a,b)[0],'different')
        self.assertTrue(changed(a,b,{'pri':'H'}))
