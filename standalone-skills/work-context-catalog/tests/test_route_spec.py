"""Explicit route sheets supply requirements, not claims about completed actions."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_route_spec import parse_spec, recorded_spec, fingerprint


SHEET = """# 복합 분기
## 업무 단계
S1. 자료 조회
S2. 대조
S3. 보고
## 판단 기준
| 판단 ID | 직전 단계 | 조건 | 참일 때 | 거짓일 때 | 참 이동 | 거짓 이동 |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | S2 | (A < B AND C = 0) OR (검사 > 1 AND 누락 ≤ 3) | 점검 | 통과 | D2 | S3 |
| D2 | D1 | 반복 ≥ 2 | 중단 | 다시 조회 | HOLD | S1 |
## 업무 지식
- 첫 조회는 반복 횟수에서 제외
"""


class RouteSpecTests(unittest.TestCase):
    def test_numbered_read_preserves_version_and_rejects_missing_lines(self):
        for marker in ['\t', '→']:
            numbered = '\n'.join(f'{n}{marker}{s}' for n, s in enumerate(SHEET.splitlines(), 1))
            title, flow, version = recorded_spec(numbered)
            self.assertEqual(('복합 분기', 2, fingerprint(SHEET)), (title, len(flow['decisions']), version))
            self.assertIsNone(recorded_spec(numbered.replace('3' + marker, '5' + marker, 1)))

    def test_requirements_have_sources_and_nested_decision_stays_linked(self):
        flow = parse_spec('\ufeff' + SHEET.replace('\n', '\r\n'))
        a, b = flow['decisions']
        self.assertEqual(a['condition'], '(A < B AND C = 0) OR (검사 > 1 AND 누락 ≤ 3)')
        self.assertEqual(a['refs'], ['업무서 L9'])
        self.assertEqual(a['basis'], '업무서 기준')
        self.assertEqual((b['after'], b['predecessor']), ('S2', 'D1'))
        self.assertEqual([(p['label'], p['target'], p['kind']) for d in (a, b) for p in d['paths']],
                         [('참', 'D2', 'next'), ('거짓', 'S3', 'next'),
                          ('참', 'HOLD', 'review'), ('거짓', 'S1', 'repeat')])
        self.assertEqual(flow['steps'][1]['status'], '업무서 기준')
        self.assertEqual(flow['knowledge'][0]['refs'], ['업무서 L12'])
        self.assertEqual(flow['knowledge'][0]['text'], '첫 조회는 반복 횟수에서 제외')
        self.assertEqual(flow['omitted'], 0)

    def test_broken_graph_and_malformed_rows_do_not_produce_partial_routes(self):
        for before, after in (('S3.', 'S4.'), ('| D2 | D1', '| D1 | D1'),
                              ('| D2 | D1', '| D2 | S2'), ('D2 | S3', 'D2 | S8'),
                              ('D2 | S3', 'HOLD | S3'), ('D2 | S3', 'D2 | S1'),
                              ('HOLD | S1', 'D2 | S1'), ('| 참 이동', '| 이동'),
                              ('| --- | ---', '| -- | ---'), ('| 중단 |', '| |'),
                              ('| D2 | D1', 'D2 | D1')):
            with self.subTest(after=after), self.assertRaises(ValueError):
                parse_spec(SHEET.replace(before, after))
        with self.assertRaisesRegex(ValueError, '반복'):
            parse_spec(SHEET.replace('S3. 보고\n', '').replace('D2 | S3', 'D2 | S1').replace('HOLD', 'S2'))

    def test_untrusted_text_and_size_limits(self):
        for value in ('https://example.org', 'api_key=private', 'token=example', '<script>x</script>',
                      '<img src=x>', 'exec(cmd)', '__import__("os")', 'a\u200bb', '한' * 1025,
                      '한\n' * 17000):
            with self.subTest(value=value[:12]), self.assertRaises(ValueError) as err:
                parse_spec(SHEET.replace('자료 조회', value))
            self.assertNotIn(value, str(err.exception))


if __name__ == '__main__':
    unittest.main()
