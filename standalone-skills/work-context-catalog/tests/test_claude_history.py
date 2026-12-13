"""Use a disposable profile, never the user's Claude or Codex transcripts."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_catalog import main
from review_notes import selected_candidates


class ClaudeHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = self.root / 'profile'
        self.projects = self.profile / 'projects'
        self.codex = self.root / 'codex'

    def log(self, folder, name, rows):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (name + '.jsonl')).write_text(''.join(json.dumps(
            dict({'type': 'user', 'uuid': f'{name}-{i}', 'sessionId': name,
                  'cwd': str(self.root / folder.name)}, **(
                row if isinstance(row, dict) else {'message': {'content': row}}))) + '\n'
            for i, row in enumerate(rows)), encoding='utf8')

    def collect(self, *args):
        with patch('work_catalog.installation_base', return_value=self.root), patch('work_catalog.Path.home', return_value=self.root), patch.dict(os.environ, {
                'CLAUDE_CONFIG_DIR': str(self.profile), 'CODEX_HOME': str(self.codex)}), \
                contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(list(args)), 0)
        summary = json.loads(stdout.getvalue())
        self.assertTrue(Path(summary['report']).is_relative_to(self.root / 'work-context-catalog'))
        return summary

    def test_default_installed_cli_writes_only_reports_under_installation_from_another_cwd(self):
        project = self.root / 'installed'
        scripts = project / '.claude/skills/work-context-catalog/source/skills/work-context-catalog/scripts'
        source = Path(__file__).resolve().parents[1] / 'scripts'
        shutil.copytree(source, scripts, ignore=shutil.ignore_patterns('__pycache__'))
        other = self.root / '다른 폴더'
        other.mkdir()
        self.log(self.projects / 'demo', 'local', ['공정별 수율을 집계해서 주간 보고서를 작성해줘.'])
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.profile), CODEX_HOME=str(self.codex))
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(scripts / 'work_catalog.py')],
                                cwd=other, env=env, capture_output=True, encoding='utf8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        output = Path(summary['report']).parent
        self.assertEqual(output.parent, project / 'work-context-catalog/outputs')
        self.assertEqual(Path(summary['markdown']).parent, output)
        self.assertEqual({p.name for p in output.iterdir()}, {'업무자산.md', '업무현황.html'})
        self.assertEqual(1, summary['observed_sessions'])
        self.assertIsInstance(summary['sop_count'], int)
        self.assertNotIn('.json', result.stdout)
        self.assertTrue({'catalog', 'actions_file', 'review_file'}.isdisjoint(summary))
        for report in output.iterdir():
            text = report.read_text(encoding='utf8')
            for filename in ('catalog.json', '업무동작.json', '개인화후보.json'):
                self.assertNotIn(filename, text, f'{report.name} points at a missing output')
        self.assertFalse((other / 'work-context-catalog').exists())
        self.assertFalse((self.profile / 'work-context-catalog').exists())

    def test_all_local_projects_without_reading_cwd_or_codex(self):
        preference = '앞으로 보고서는 결론부터 작성해줘.'
        self.log(self.projects / 'private-folder', 'one', [
            '생산 실적을 조회하고 월별로 집계해줘.',
            {'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'id': 'a', 'name': 'Skill', 'input': {'skill': 'oracle-query'}}]}},
            preference, '수율은 양품 수를 투입 수로 나눈 비율이다. 단, 재작업은 제외한다.'])
        self.log(self.projects / 'two', 'two', [preference, '생산 실적을 조회하고 월별로 집계해줘.'])
        self.log(self.projects / 'one' / 'subagents', 'nested', ['앞으로 항상 영어로 작성해줘.'])
        self.log(self.codex / 'sessions', 'codex', ['엑셀 파일을 분석해줘'])
        self.log(self.root / '.claude/projects/third', 'third', ['미선택 프로필을 분석해줘'])
        summary = self.collect('--include-json')
        self.assertEqual((summary['history_status'], summary['projects'], summary['observed_sessions']),
                         ('ready', 2, 2))
        output = Path(summary['report']).parent
        page = Path(summary['report']).read_text(encoding='utf8')
        self.assertIn('/oracle-query', page)
        self.assertIn('여러 프로젝트에서 같은 이름으로 요청한 업무', page)
        self.assertIn('대표 요청 순서', page)
        section = page.split('id="account-map"', 1)[1].split('</section>', 1)[0]
        self.assertNotIn('결론부터 결과물 작성', section)
        self.assertNotIn('재작업 대상 선별', section)
        self.assertNotIn('private-folder', page)
        self.assertIn('재작업은 제외한다', page)
        review = json.loads(Path(summary['review_file']).read_text(encoding='utf8'))
        self.assertEqual([(n['status'], n['count']) for n in review['candidates']], [('inactive', 2), ('draft', 1)])
        self.assertNotIn('account_map', json.loads((output / 'catalog.json').read_text(encoding='utf8')))
        selected = selected_candidates(output / '개인화후보.json', ['M01', 'K01'])
        self.assertEqual([row['status'] for row in selected['candidates']], ['inactive', 'draft'])
        self.assertFalse(selected['saved'])
        self.assertEqual(self.collect('--provider', 'all')['observed_sessions'], 3)
        self.assertFalse((self.root / '.work-notes').exists())

    def test_only_human_sources_and_deduplicate_copies(self):
        sentence = '앞으로 보고서는 결론부터 작성해줘.'
        rows = [{'type': 'assistant', 'message': {'content': sentence}},
                {'isCompactSummary': True, 'message': {'content': sentence}},
                {'isMeta': True, 'message': {'content': sentence}},
                {'message': {'content': [{'type': 'tool_result', 'content': sentence}]}},
                '앞으로 API 키는 secret=abc123 으로 기억해줘.']
        self.log(self.projects / 'p', 'one', rows)
        self.assertEqual(self.collect()['memory_candidates'], 0)
        self.log(self.projects / 'p', 'one', [sentence])
        self.log(self.projects / 'copy', 'one', [sentence])
        result = self.collect('--include-json')
        self.assertEqual(result['observed_sessions'], 1)
        review = json.loads(Path(result['review_file']).read_text(encoding='utf8'))
        self.assertEqual(review['candidates'][0]['count'], 1)

    def test_missing_empty_and_limits(self):
        self.assertEqual(self.collect()['history_status'], 'partial')
        self.projects.mkdir(parents=True)
        self.assertEqual(self.collect()['history_status'], 'empty')
        for i in range(2):
            self.log(self.projects, str(i), ['엑셀 데이터를 분석해줘'])
        self.assertEqual(self.collect('--max-session-files', '1')['history_status'], 'partial')
        self.assertNotIn('review_file', self.collect('--summary-only'))
