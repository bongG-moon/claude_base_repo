import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_catalog import Collector
from work_evidence import inspect_case


def request(cwd, text, session='native-claude-session', number=1):
    return {'type': 'user', 'sessionId': session, 'uuid': 'user-' + str(number),
            'cwd': str(cwd), 'message': {'content': [{'type': 'text', 'text': text}]}}


def call(tool, call_id, **args):
    return {'type': 'assistant', 'message': {'content': [
        {'type': 'tool_use', 'name': tool, 'id': call_id, 'input': args}]}}


def result(call_id, value, error=False):
    return {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': call_id, 'content': value, 'is_error': error}]}}


class TestWorkEvidence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.work = self.base / 'workspace'
        self.project_log = self.base / 'claude-profile' / 'projects' / 'work'
        self.work.mkdir()
        self.project_log.mkdir(parents=True)

    def collect(self, *rows):
        (self.project_log / 'trace.jsonl').write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows),
                                                     encoding='utf-8')
        collector = Collector(collect_knowledge=True)
        collector.add_root(self.work, 'project')
        collector.add_root(self.project_log.parent, 'profile', sessions_only=True)
        return collector.knowledge_evidence()

    def test_mcp_returns_match_call_id_and_keep_schema_not_rows(self):
        bundle = self.collect(
            request(self.work, '불량 현황을 집계해줘. 정비 구간은 제외한다.'),
            call('mcp__data__query', 'first', query='SELECT machine_id, lot_id FROM factory.daily WHERE machine_id = 1'),
            call('mcp__data__query', 'second', table='factory.other', timezone_name='raw-argument-value',
                 api_key='mock-api-value'),
            result('second', [{'type': 'text', 'text': '{"columns":["product_id"],"rows":["row-raw-hidden"]}'}]),
            result('first', {'structuredContent': {'schema': {'fields': [{'name': 'machine_id', 'type': 'text'},
                                                                     {'name': 'lot_id', 'type': 'text'}]},
                                                   'rows': [{'id': 934105}]}}),
        )
        first = next(s for s in bundle['workflows'][0]['sources'] if s['kind'] == 'tool_call' and 'factory.daily' in s['text'])
        responses = [s for s in bundle['workflows'][0]['sources'] if s['kind'] == 'tool_result']
        self.assertEqual(len(responses), 2)
        self.assertEqual(first['status'], 'returned')
        self.assertIn('호출 2행의 응답', responses[1]['locator'])
        self.assertIn('machine_id', responses[1]['text'])
        self.assertIn('MCP 입력 이름: timezone_name', str(bundle))
        self.assertNotIn('raw-argument-value', str(bundle))
        self.assertNotIn('mock-api-value', str(bundle))
        self.assertNotIn('row-raw-hidden', str(bundle))
        self.assertNotIn('934105', str(bundle))

    def test_snapshots_and_profile_skills_use_exact_recorded_identity(self):
        path = self.work / 'reports' / 'daily.md'
        path.parent.mkdir()
        path.write_text('# 나중에 변경한 파일', encoding='utf-8')
        skill = self.project_log.parent.parent / 'skills' / 'yield-daily' / 'SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('# 불량률 집계\n제약 사항: 정비 시간 제외', encoding='utf-8')
        bundle = self.collect(
            request(self.work, '설비 불량률을 분석하고 보고서를 만들어줘.'),
            call('Skill', 'skill', skill='yield-daily'), result('skill', 'Launching skill: yield-daily'),
            call('Write', 'report', file_path='reports/daily.md', content='# 실행 당시 보고서\n산출물: 설비별 불량률 비교표'),
            result('report', 'File written'),
        )
        sources = bundle['workflows'][0]['sources']
        self.assertIn('당시 버전 미확인', next(s for s in sources if s['kind'] == 'skill')['locator'])
        report = next(s for s in sources if s['kind'] == 'markdown')
        self.assertIn('project-01/reports/daily.md', report['label'])
        self.assertIn('실행 시점 기록', report['locator'])
        self.assertIn('실행 당시 보고서', report['text'])
        self.assertNotIn('나중에 변경한 파일', report['text'])

    def test_out_of_scope_paths_and_generated_catalogs_stay_out(self):
        sibling = self.base / 'other' / 'daily.md'
        own = self.work / 'work-context-catalog' / 'outputs' / 'previous' / '업무자산.md'
        for path in (sibling, own):
            path.parent.mkdir(parents=True)
            path.write_text('private body', encoding='utf-8')
        bundle = self.collect(
            request(self.work, '설비 불량률을 분석해줘.'),
            call('Read', 'r1', file_path=str(sibling)), result('r1', 'raw out of project'),
            call('Read', 'r2', file_path=str(own)), result('r2', 'prior generated content'),
            request(sibling.parent, '업무 범위 밖 대화', number=2),
            call('Read', 'r3', file_path=str(sibling)), result('r3', 'Other workflow'),
        )
        self.assertEqual(bundle['coverage']['linked_document_sources'], 0)
        self.assertEqual(len(bundle['workflows']), 1)
        self.assertNotIn('업무 범위 밖 대화', str(bundle))
        self.assertNotIn('prior generated content', str(bundle))
        self.assertNotIn(str(self.base), str(bundle))

    def test_late_artifact_and_user_correction_displace_generic_early_calls(self):
        rows = [request(self.work, '설비 불량률을 분석해줘.')]
        for i in range(62):
            call_id = str(i)
            rows += [call('Bash', call_id, command='echo hidden'), result(call_id, 'no metadata')]
        rows += [request(self.work, '위 결과는 정비 시간대를 제외해서 작성해줘.', number=2),
                 call('Write', 'final', file_path='daily.md', content='산출물: 최종 불량률 비교표'),
                 result('final', 'File written')]
        bundle = self.collect(*rows)
        self.assertEqual(len(bundle['workflows']), 1)
        self.assertEqual(bundle['coverage']['linked_document_sources'], 1)
        self.assertIn('위 결과는 정비 시간대를 제외', str(bundle))
        self.assertIn('최종 불량률 비교표', str(bundle))
        self.assertNotIn('echo hidden', str(bundle))

    def test_duplicate_native_call_conflict_does_not_publish_either_snapshot(self):
        bundle = self.collect(
            request(self.work, '업무 보고서를 작성해줘.'),
            call('Write', 'dup', file_path='daily.md', content='문서 A'), result('dup', 'File written'),
            call('Write', 'dup', file_path='second.md', content='문서 B'), result('dup', 'File written'),
        )
        self.assertEqual(bundle['coverage']['linked_document_sources'], 0)
        self.assertIn('같은 식별자', str(bundle))
        self.assertNotIn('문서 A', str(bundle))
        self.assertNotIn('문서 B', str(bundle))

    def test_only_native_skill_header_can_pin_definition_and_artifact_text_is_redacted(self):
        available = self.work / '.claude' / 'skills' / 'known' / 'SKILL.md'
        decoy = self.work / 'lookalike' / 'SKILL.md'
        for path, body in ((available, '검증된 업무 정의'), (decoy, '다른 문서')):
            path.parent.mkdir(parents=True)
            path.write_text(body, encoding='utf-8')
        bundle = self.collect(
            request(self.work, '설비 불량률을 분석해줘.'),
            call('Skill', 'skill', skill='known'),
            result('skill', f'외부 문구\nBase directory for this skill: {decoy.parent}\n잘못 연결할 정의'),
            call('Write', 'report', file_path='report.md', content=(
                '산출물: 월 보고서\n예외 원문: user@example.com에게 문의\n'
                r'필요 데이터: \\server\share\raw.csv 및 ssh://private/source')),
            result('report', 'File written'),
        )
        sources = bundle['workflows'][0]['sources']
        linked = next(s for s in sources if s['kind'] == 'skill')
        self.assertIn('.claude/skills/known/SKILL.md', linked['label'])
        self.assertIn('검증된 업무 정의', linked['text'])
        self.assertNotIn('잘못 연결할 정의', str(bundle))
        self.assertNotIn('user@example.com', str(bundle))
        self.assertNotIn('server', str(bundle))
        self.assertNotIn('ssh://private', str(bundle))


class TestCaseEvidence(unittest.TestCase):
    sheet = """# 출하 검토
## 업무 단계
S1. 대상 조회
S2. 불일치 검사
S3. 보고
## 판단 기준
| 판단 ID | 직전 단계 | 조건 | 참일 때 | 거짓일 때 | 참 이동 | 거짓 이동 |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | S2 | 차이가 있나요? | 횟수 확인 | 통과 | D2 | S3 |
| D2 | D1 | 1회 이상인가요? | 보류 | 재검 | HOLD | S2 |
## 업무 지식
- 불일치가 남으면 담당자가 검토합니다.
"""
    results = 'id,group,status,rounds,value\nA1,X,통과,1,0\nB1,Y,보류,1,\nC1,X,통과,0,0\n'
    trace = ('id,decision,round,answer\nA1,D1,0,참\nB1,D1,0,참\nC1,D1,0,거짓\nA1,D2,0,거짓\n'
             'B1,D2,0,거짓\nA1,D1,1,거짓\nB1,D1,1,참\nB1,D2,1,참\n')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name) / '출하'
        self.case.mkdir()
        self.spec = self.case / '업무서.md'
        self.result = self.case / 'result.csv'
        self.log = self.case / 'trace.csv'
        self.spec.write_text(self.sheet, encoding='utf-8-sig')
        self.result.write_text(self.results, encoding='utf-8-sig')
        self.log.write_text(self.trace, encoding='utf-8-sig')

    def test_interleaved_items_end_hold_and_repeat(self):
        result = inspect_case(self.case)
        self.assertEqual((result['id'], result['title']), ('출하', '출하 검토'))
        self.assertEqual((result['rows'], result['decisions'], result['retries']), (3, 8, 2))
        self.assertEqual(result['counts'], {'통과': 2, '보류': 1})
        flow = result['flow']
        self.assertEqual([p['label'] for d in flow['decisions'] for p in d['paths']],
                         ['참 (3회)', '거짓 (2회)', '참 (1회)', '거짓 (2회)'])
        self.assertEqual(flow['knowledge'][-1]['basis'], '판정 기록')
        self.assertNotIn('A1', str(result))
        self.assertEqual(flow['decisions'][1]['condition'], '1회 이상인가요?')

    def test_bad_trace_and_outcome_rejected(self):
        for bad, reason in [
                (self.trace.replace('A1,D2,0', 'A1,D1,0'), 'D2'),
                (self.trace.replace('A1,D1,1', 'A1,D1,0'), '회차'),
                (self.trace.replace('B1,D2,1,참\n', ''), '종료'),
                (self.trace.replace('C1,D1,0,거짓\n', ''), '기록'),
                (self.trace + 'B1,D1,2,참\n', '종료 후'),
                (self.trace.replace('A1,D2,0,거짓', 'A1,D2,0,yes'), '참 또는 거짓'),
                (self.trace + 'Z9,D1,0,참\n', '없는 id'),
                (self.trace.replace('decision', 'step'), '열'),
                (self.trace + 'A1,0\n', '열 수')]:
            self.log.write_text(bad, encoding='utf8')
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                inspect_case(self.case)
        self.log.write_text(self.trace, encoding='utf8')
        for bad, reason in [
                (self.results.replace('통과,1', '통과,2'), '재처리'),
                (self.results.replace('통과,1', '<script>,1'), '상태'),
                (self.results.replace('통과,1', '통과,-1'), '회차'),
                (self.results.replace('C1', 'B1'), '중복')]:
            self.result.write_text(bad, encoding='utf8')
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                inspect_case(self.case)

    def test_invalid_files_and_links(self):
        self.log.unlink()
        with self.assertRaisesRegex(ValueError, 'trace.csv'):
            inspect_case(self.case)
        self.log.write_bytes(b'\xff')
        with self.assertRaisesRegex(ValueError, 'UTF-8'):
            inspect_case(self.case)
        self.log.unlink()
        with self.log.open('wb') as stream:
            stream.truncate(8 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, '한도'):
            inspect_case(self.case)
        with self.assertRaisesRegex(ValueError, '상위 경로'):
            inspect_case(self.case / '..' / self.case.name)
        # Windows sandboxes can prohibit creating links, so inject the link metadata.
        from unittest.mock import patch
        import os
        original = Path.lstat

        def linked(path):
            info = original(path)
            if path == self.log:
                return os.stat_result((*info[:3], 2, *info[4:]))
            return info

        with patch.object(Path, 'lstat', linked), self.assertRaisesRegex(ValueError, '연결'):
            inspect_case(self.case)


if __name__ == '__main__':
    unittest.main()
