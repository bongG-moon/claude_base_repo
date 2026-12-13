import sys
from tempfile import TemporaryDirectory
from textwrap import indent
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_rule_python import PythonRules, case_source, comparison_shape


def traced(condition):
    return (f"flag = {condition}\n"
            "trace.append((key, 'D2', turn, '참' if flag else '거짓'))\n"
            "if not flag: pass\n")


class PythonRuleTests(unittest.TestCase):
    def test_case_sources_show_only_logged_predicates(self):
        with TemporaryDirectory() as folder:
            script = Path(folder) / 'analysis.py'
            code = ("trace.append((key,'D1',0,'참' if unreg or invalid else '거짓'))\n"
                    "if unreg or invalid: pass\n" + traced("qty>2") +
                    "raise RuntimeError('never execute')\n")
            script.write_text(code, encoding='utf8')
            meta = {}
            found = case_source(folder, ['D1','D2','D3'], metadata=meta)
            self.assertEqual(found['D1'], {'source_text':'unreg or invalid', 'source_location':'analysis.py 2행'})
            self.assertEqual(found['D2'], {'source_text':'qty>2', 'source_location':'analysis.py 3행'})
            self.assertNotIn('D3', found)
            self.assertEqual(meta, {'program': 'analysis.py', 'shape':comparison_shape(code)})
            # Evidence-only flags must not change the set of auditable conditions.
            with self.assertRaises(ValueError):
                PythonRules(code).find('trace:D1')
            for predicate in ('d1', '(m is None) or base <= 0 or billed < 0'):
                script.write_text(code.replace('unreg or invalid', predicate), encoding='utf8')
                self.assertEqual(case_source(folder, ['D1'])['D1']['source_text'], predicate)
            for unsafe in (code.replace('if unreg or invalid:', 'if invalid:'),
                           code.replace('unreg or invalid','is_good()'),
                           code.replace('unreg or invalid','secret or invalid'),
                           code.replace("0,'참'", "0,'거짓'"),
                           code.replace('if unreg or invalid:', 'refresh()\nif unreg or invalid:'),
                           code.replace('D2','D1')):
                script.write_text(unsafe, encoding='utf8')
                self.assertEqual(case_source(folder, ['D1']), {})
            script.write_text(code, encoding='utf8')
            (script.parent/'other.py').write_text('',encoding='utf8')
            self.assertEqual(case_source(folder, ['D1'], metadata=meta), {})
            self.assertEqual(meta, {})

    def test_case_sources_skip_links_missing_and_outside_inputs(self):
        with TemporaryDirectory() as location:
            folder = Path(location)/'case'
            folder.mkdir()
            outside = folder.parent/'analysis.py'
            outside.write_text(traced('qty>4'), encoding='utf8')
            self.assertEqual(case_source(folder, ['D2']), {})
            self.assertEqual(case_source(folder/'..', ['D2']), {})
            # A double-linked file must be refused before opening it. Windows may not allow
            # creation of real hard links in the test directory.
            script = folder/'analysis.py'
            script.write_text(traced('qty>4'),encoding='utf8')
            original = Path.lstat
            linked = type('Linked', (), {'st_nlink':2, 'st_mode':original(script).st_mode})
            with patch.object(Path,'lstat',lambda path: linked if path==script else original(path)):
                self.assertEqual(case_source(folder, ['D2']), {})

    def test_comparison_shape_only_masks_direct_numeric_operands(self):
        src = "base = 11\nif qty*100 >= 5 and grade == 'A': retry(1)\n"
        key = comparison_shape(src)
        self.assertRegex(key, '^[0-9a-f]{64}$')
        self.assertEqual(key,comparison_shape(src.replace('5','80') + '# comment\n'))
        for a, b in [('11','10'),('100','101'),('>=','>'),('qty','stock'),('A','B'),('retry(1)','retry(2)')]:
            self.assertNotEqual(key, comparison_shape(src.replace(a,b)))
        self.assertNotEqual(comparison_shape('if x == True: pass'),comparison_shape('if x == False: pass'))
        self.assertEqual(comparison_shape('if -9 < x < 100: pass'),comparison_shape('if 0 < x < 9: pass'))
        for text in ('', 'print(1)', 'if x == :', 'x'*530000):
            self.assertEqual(comparison_shape(text),'')

    def test_candidates_prioritize_unique_traces_and_extract_aliases(self):
        code = ("if ready > 4: pass\n"
                "count, total = int(row['defects']), int(row['tested'])\n"
                "rate = 10000 * count // total\n"
                "grade = row['priority'].strip().upper()\n" +
                traced("rate >= target and count >= 5 or grade == 'H'") +
                "done = rounds >= 2\nif done: pass\nwhile remaining > 0: break\n")
        rules = PythonRules(code)
        hints = rules.candidates()
        self.assertEqual([row['selector'] for row in hints],
                         ['trace:D2', 'if@1', 'done@8', 'while@10'])
        self.assertIn('rate=((10000*count)//total)', hints[0]['hints'])
        self.assertIn('count=defects', hints[0]['hints'])
        self.assertIn('grade=priority', hints[0]['hints'])
        for row in hints:
            self.assertEqual((row['line'], row['expr']), rules.find(row['selector']))
        self.assertEqual(PythonRules(traced('turn >= 2')).candidates()[0]['hints'], 'turn=trace.round')

    def test_candidates_are_bounded_and_do_not_copy_source_values(self):
        source = ("import missing_dependency\n"
                  "n = int(row['api_key'])\n"
                  "label = 'hidden-payload'\n"
                  "if email == 'a': pass\nif token == 'token': pass\n"
                  "if pwd == 'x': pass\nif key == '123456': pass\n"
                  "if cfg['file'] == '/tmp/sample': pass\n"
                  "if sensitive(): pass\n"
                  "if n == 'abc': pass\n"
                  "alias = n\nif alias == 'def': pass\n"
                  "checked: bool\nif checked: pass\n")
        self.assertEqual(PythonRules(source).candidates(), [])
        self.assertEqual(len(PythonRules('if n >= 1: pass\n' * 200).candidates()), 24)

    def test_hint_scope_is_local_to_each_called_function(self):
        code = ("amount = row['total']\n"
                "def calculate(amount):\n"
                "    if amount >= 2: pass\n"
                "calculate(0)\n")
        self.assertEqual(PythonRules(code).candidates()[0]['hints'], '')

    def test_ambiguous_exception_and_match_branches(self):
        a, b = traced('n >= 5'), traced('n >= 8')
        for code in ('try:\n' + indent(a, '    ') + 'except ValueError:\n' + indent(b, '    '),
                     'match key:\n    case 1:\n' + indent(a, '        ') + '    case _:\n' + indent(b, '        ')):
            with self.assertRaises(ValueError):
                PythonRules(code).find('trace:D2')
        self.assertEqual(PythonRules('try:\n    pass\nexcept ValueError:\n' + indent(b, '    ')).find('flag')[1], 'n >= 8')

    def test_source_predicate_tracks_actual_threshold_and_trace(self):
        for value in (5, 8):
            source = traced(f"(rate >= goal and count >= {value}) or critical == 1")
            rules = PythonRules(source)
            for selector in ('flag', 'flag@1', 'trace:D2'):
                self.assertEqual(rules.find(selector), (1, f"rate >= goal and count >= {value} or critical == 1"))

    def test_explicit_locations_do_not_guess_across_assignments(self):
        source = ("if qty > 0: pass\nwhile turns < 3: break\n"
                  "ok: bool = score >= 7\nif ok: pass\nok = score > 9\nif ok: pass")
        rules = PythonRules(source)
        self.assertEqual(rules.find('if@1'), (1, 'qty > 0'))
        self.assertEqual(rules.find('while@2'), (2, 'turns < 3'))
        self.assertEqual(rules.find('ok@3'), (3, 'score >= 7'))
        self.assertEqual(rules.find('ok@5'), (5, 'score > 9'))
        with self.assertRaises(ValueError):
            rules.find('ok')

    def test_source_only_shows_exact_predicate(self):
        code = "승인 = (qty>=5 and price > 0) or bad==1\nif 승인: pass"
        self.assertEqual(PythonRules(code).evidence('승인'), (1, '(qty>=5 and price > 0) or bad==1'))
        self.assertEqual(PythonRules(code).evidence('if@2'), (2, '승인'))
        self.assertEqual(PythonRules("if 등급 == \"H\": call()").evidence('if@1'), (1,'등급 == "H"'))
        self.assertEqual(PythonRules(traced("(a >= 2 and\n        b<=6) or c==1")).evidence('trace:D2'),
                         (1, "(a >= 2 and\n        b<=6) or c==1"))
        for expr in ('a > 1 and call()', 'token == 1', "a == '999999'", 'a > 1' + ' '*600 + ' and b < 5',
                     "(a > 1 and # credential\n b <= 3)", "cfg['file'] == 'raw'"):
            self.assertIsNone(PythonRules(traced(expr)).evidence('trace:D2'))

    def test_retry_requires_shared_counter_two_exits_and_unconditional_increment(self):
        loop = ("while True:\n"
                "    flag = n > 1\n"
                "    trace.append((key, 'D2', step, '참' if flag else '거짓'))\n"
                "    if not flag: break\n"
                "    stop = step >= 2\n"
                "    trace.append((key, 'D3', step, '참' if stop else '거짓'))\n"
                "    if stop: break\n"
                "    step += 1\n"
                "    if refresh: n = qty\n")
        p = PythonRules(loop)
        self.assertEqual(p.retry_links(), {'trace:D3':'trace:D2'})
        self.assertEqual(p.retry_links(['trace:D2']), {})
        changes = [('True', 'again'), ('if stop', 'if not stop'), ('not flag', 'flag'),
                   ('step += 1', 'step += 2'), ('step += 1', 'if check: step += 1'),
                   ('step += 1', 'step += 1; step = 0'), ("key, 'D3'", "other, 'D3'"),
                   ("'D3', step", "'D3', n"), ('step >= 2', 'n >= 2'),
                   ('if stop: break', 'if stop: return'), ('n = qty','break')]
        for old, new in changes:
            with self.subTest(new=new):
                self.assertEqual(PythonRules(loop.replace(old, new)).retry_links(), {})
        self.assertEqual(PythonRules(loop + loop).retry_links(), {})

    def test_ambiguous_disconnected_or_falsified_trace_needs_review(self):
        source = traced('num >= 5')
        for altered in (source * 2, source.replace('not flag', 'not other'),
                        source.replace('if not flag', 'flag = False\nif not flag'),
                        source.replace('참', '거짓'), source.replace('trace.', 'events.'),
                        source.replace('not flag', 'flag and another'),
                        'if False:\n    ' + source.replace('\n', '\n    '),
                        'def never_called():\n    ' + source.replace('\n', '\n    ')):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                PythonRules(altered).find('trace:D2')
        with self.assertRaises(ValueError):
            PythonRules('flag = count >= 7\nprint(flag)').find('flag')

    def test_dead_tail_and_duplicate_declaration_do_not_replace_active_check(self):
        code = ("def classify(x):\n    eligible = x >= 5\n    if eligible: return 1\n    return 0\n"
                "    eligible = x >= 1\n    if eligible: pass\nclassify(3)")
        self.assertEqual(PythonRules(code).find('eligible'), (2, 'x >= 5'))

    def test_summary_is_bounded_and_not_execution(self):
        code = ("import package_not_installed\nraise RuntimeError('private')\n"
                "def service(secret):\n    rows = pd.read_csv(secret)\n"
                "    for key in rows:\n        if key: rows.merge(meta).groupby(key).agg()\n"
                "    os.path.join('private', 'path')\n")
        summary = PythonRules(code).summary()
        self.assertEqual(summary, dict(branches=1, loops=1, functions=1,
                                      operations=['CSV 읽기', '표 결합', '그룹별 집계']))
        self.assertEqual(PythonRules("x = os.path.join(a,b); y = ','.join(items)").summary()['operations'], [])

    def test_inputs_are_bounded_and_syntax_errors_do_not_echo_source(self):
        for code in ('', 'private ???', 'x' * 524289, '(a+' * 100 + '1' + ')' * 100):
            with self.assertRaises(ValueError) as caught:
                PythonRules(code)
            self.assertNotIn('private', str(caught.exception))
        for selector in ('trace:A', '*', 'if@0', 'while@-1', 'flag ==='):
            with self.assertRaises(ValueError):
                PythonRules(traced('n > 0')).find(selector)
