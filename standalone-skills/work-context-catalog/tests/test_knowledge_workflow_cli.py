import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'work_catalog.py'


class KnowledgeWorkflowCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.sessions = self.root / 'profile' / 'projects' / 'project'
        self.sessions.mkdir(parents=True)
        self.skill = self.project / '.claude' / 'skills' / 'defect-review' / 'SKILL.md'
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text('# 불량 검토\n## 제약과 예외\n- 설비 ID별 비교군을 유지합니다.\n', encoding='utf-8')
        self.report = self.project / 'defect-review.md'
        self.report.write_text('# 다른 버전의 보고서\n## 필요 데이터\n- unrelated_current_column\n', encoding='utf-8')
        self.snapshot = ('# 주간 불량 검토\n'
                         '## 업무 절차\n1. 검사 일자에 정비 기록이 있는지 확인한다.\n'
                         '- 정비 중이면 별도 확인 목록에 남긴다.\n'
                         '- 그 외에는 설비별 비교표에 반영한다.\n'
                         '## 제약과 예외\n- 정비 구간은 제외합니다.\n'
                         '## 업무 용어\n| 용어 | 뜻 |\n| --- | --- |\n'
                         '| 검사 LOT | 동일 검사 조건을 공유하는 묶음 |\n'
                         '## 검증 기준\n- 설비별 합계를 원본 검사 수량과 대조한다.\n'
                         '## 산출물\n- 설비 및 LOT별 비교표와 확인 대상 목록\n')
        rows = [self.row('user', '주간 불량 검토를 정리해줘. 정비 구간은 비교에서 제외해줘.')]
        rows.extend(self.exchange('s', 'Skill', {'skill': 'defect-review'}, 'Launching skill: defect-review'))
        rows.extend(self.exchange('q', 'mcp__qa__defect_metrics', {'table': 'inspection', 'columns': ['equipment_id', 'lot_id']},
                                  '{"columns":["defect_count"],"row_count":2,"rows":["no_raw_values"]}'))
        rows.extend(self.exchange('w', 'Write', {'file_path': str(self.report), 'content': self.snapshot}, 'File written'))
        (self.sessions / 'history.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')

    def row(self, role, content):
        return {'type': role, 'cwd': str(self.project), 'sessionId': 'report-example',
                'message': {'role': role, 'content': content}}

    def exchange(self, ref, tool, args, result):
        return [self.row('assistant', [{'type': 'tool_use', 'id': ref, 'name': tool, 'input': args}]),
                self.row('user', [{'type': 'tool_result', 'tool_use_id': ref, 'content': result}])]

    def run_cli(self, *args, expect=0):
        run = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(SCRIPT), *map(str, args)],
                             cwd=self.root, capture_output=True, text=True, encoding='utf-8', timeout=25)
        self.assertEqual(run.returncode, expect, run.stderr)
        return json.loads(run.stdout) if expect == 0 else run.stderr

    def test_project_scope_filters_external_mixed_and_unknown_sessions_before_delivery(self):
        marker = 'OUTSIDE_PRIVATE_MARKER'
        for name, directories in [('outside', [self.root]), ('mixed', [self.project, self.root]), ('unknown', [None])]:
            records = []
            for cwd in directories:
                record = self.row('user', marker)
                record['sessionId'] = name
                record['cwd'] = str(cwd) if cwd else None
                records.append(json.dumps(record))
            (self.sessions / (name + '.jsonl')).write_text('\n'.join(records), encoding='utf-8')
        common = ['--root', self.project, '--profile-root', self.sessions, '--include-intents']
        private = self.root / 'evidence.json'
        output = self.root / 'project-results'
        report = self.run_cli(*common, '--session-scope', 'project', '--output', output, '--evidence-out', private)
        self.assertEqual(report['observed_sessions'], 1)
        self.assertEqual(report['session_skip_reasons']['outside_or_mixed_project'], 2)
        self.assertEqual(report['session_skip_reasons']['unconfirmed_project'], 1)
        for path in [private, *output.iterdir()]:
            self.assertNotIn(marker, path.read_text(encoding='utf-8'))
        full = self.run_cli(*common, '--output', self.root / 'all')
        self.assertEqual(full['observed_sessions'], 4)
        self.assertEqual(full['session_scope'], 'account')

    def test_native_trace_with_skill_query_and_historical_markdown(self):
        path = self.root / 'initial'
        private = self.root / '.work' / 'evidence.json'
        info = self.run_cli('--root', self.project, '--profile-root', self.sessions,
                            '--output', path, '--evidence-out', private)
        self.assertEqual(info['knowledge_workflows'], 1)
        self.assertEqual(info['knowledge_sources']['tool_result'], 3)
        self.assertEqual(info['knowledge_sources']['skill'], 1)
        self.assertEqual(info['knowledge_sources']['markdown'], 1)
        self.assertEqual(set(info['knowledge_fields']), {'procedure', 'constraints', 'data', 'outputs'})
        self.assertGreater(info['knowledge_coverage']['flow_branches'], 0)
        self.assertGreater(info['knowledge_coverage']['domain_terms'], 0)
        self.assertGreater(info['knowledge_coverage']['domain_rules'], 0)
        bundle = json.loads(private.read_text(encoding='utf-8'))['evidence']
        workflow, = bundle['workflows']
        focused = self.run_cli('focus', '--evidence', private, '--id', workflow['id'],
                               '--output', self.root / 'selected')
        self.assertEqual(json.loads(Path(focused['evidence']).read_text(encoding='utf-8')), workflow)
        template = json.loads(Path(focused['draft']).read_text(encoding='utf-8'))
        self.assertEqual(template['workflows'], [{'id': workflow['id'], 'facts': {}}])
        self.run_cli('focus', '--evidence', private, '--id', 'missing', '--output', self.root / 'missing', expect=2)
        self.assertFalse((self.root / 'missing').exists())
        source = next(s for s in workflow['sources'] if s['kind'] == 'markdown')
        self.assertIn('설비 및 LOT별 비교표', source['text'])
        self.assertNotIn('unrelated_current_column', source['text'])
        self.assertNotIn('no_raw_values', private.read_text(encoding='utf-8'))

        initial = (path / '업무자산.md').read_text(encoding='utf-8')
        for item in ('defect_count', 'equipment_id', '정비 구간', '설비 및 LOT별 비교표', 'JSONL',
                     '별도 확인 목록', '설비별 비교표에 반영', '동일 검사 조건을 공유하는 묶음', '원본 검사 수량과 대조'):
            self.assertIn(item, initial.replace('\\_', '_'))
        self.assertNotIn('no_raw_values', initial)
        baseline = path / 'catalog.json'
        self.assertNotIn('knowledge_analysis', json.loads(baseline.read_text(encoding='utf-8')))

        draft = self.root / '.work' / 'draft.json'
        candidate = {'text': '비교표에 제외한 정비 구간의 확인 결과를 별도로 표시할 후보입니다.', 'refs': [source['id']]}
        refs = [source['id']]
        alternative = {'label': '정비 기록 확인', 'action': '별도 확인 목록에 올릴 대상을 점검한다', 'refs': refs}
        term = {'term': '정비 확인 구간', 'meaning': '비교 전 별도로 확인하는 구간이라는 해석', 'refs': refs}
        data = {'version': 1, 'workflows': [{
            'id': workflow['id'], 'facts': {'outputs': [candidate]},
            'flow': {'steps': [{'text': '비교 구간을 먼저 확인한다', 'refs': refs}],
                     'branches': [{'condition': '정비 구간인지 검토', 'refs': refs, 'paths': [alternative]}]},
            'domain_knowledge': {'terms': [term], 'rules': [
                {'kind': 'validation', 'text': '제외한 기간과 비교 대상이 섞이지 않았는지 확인한다', 'refs': refs}]},
        }]}
        draft.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        output = self.root / 'refined'
        self.run_cli('refine', '--baseline', baseline, '--evidence', private, '--draft', draft, '--output', output)
        refined = (output / '업무자산.md').read_bytes()
        self.assertIn(candidate['text'].encode(), refined)
        self.assertIn('해석 후보'.encode(), refined)
        for item in ('비교 구간을 먼저 확인한다', alternative['action'], term['meaning'], '제외한 기간과 비교 대상'):
            self.assertIn(item.encode(), refined)
        page = (output / '업무현황.html').read_text(encoding='utf-8')
        embedded = re.search(r'data:text/markdown(?:;charset=utf-8)?;base64,([A-Za-z0-9+/=]+)', page, re.I)
        self.assertIsNotNone(embedded)
        self.assertEqual(base64.b64decode(embedded[1]), refined)

        alternative['refs'] = ['missing_source']
        draft.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        rejected = self.root / 'rejected'
        self.run_cli('refine', '--baseline', baseline, '--evidence', private, '--draft', draft,
                     '--output', rejected, expect=2)
        self.assertFalse(rejected.exists())


if __name__ == '__main__':
    unittest.main()
