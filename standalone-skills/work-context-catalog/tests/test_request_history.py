"""Only synthetic project-scoped Claude history, no actual profile reads."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_request_history import _key, requests_for


class RequestHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.project = self.base / '가상-업무'
        self.project.mkdir()
        self.profile = self.base / 'local'
        self.directory = self.profile / 'projects' / _key(self.project)
        self.directory.mkdir(parents=True)
        self.sid = 'abcd1234-1234-5678-9123-123456789abc'
        self.path = self.directory / (self.sid + '.jsonl')
        self.text = '재고/B 폴더는 부족량이 0 초과이고 납기가 2일 이하면 긴급으로 처리해줘.'
        self.folders = [self.project / '재고/A', self.project / '재고/B']

    def turn(self, text=None, **overrides):
        return dict({'type':'user', 'sessionId': self.sid, 'cwd':str(self.project),
                     'message':{'role':'user', 'content': text or self.text}}, **overrides)

    def write(self, *rows):
        self.path.write_text('\n'.join(json.dumps(row) for row in rows), encoding='utf-8')

    def requests(self, **kwargs):
        return requests_for(self.project, self.folders, profile=self.profile, **kwargs)

    def test_candidates_are_recent_bounded_deduplicated_and_scoped(self):
        self.write(*(self.turn('최대 %d회까지 해줘' % i) for i in range(9)), self.turn(),
                   self.turn([{'type': 'text', 'text': self.text}]))
        with patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.profile)):
            items = requests_for(self.project, self.folders)
        self.assertEqual(items, self.requests(session_id=self.sid))
        self.assertEqual(len(items), 6)
        self.assertEqual((items[0]['text'], items[0]['folder']), (self.text, 2))
        self.assertEqual((items[1]['text'], items[1]['folder']), ('최대 8회까지 해줘', 0))
        self.assertRegex(items[0]['id'], '^R[a-f0-9]{12}$')
        self.assertNotIn(self.sid, str(items))
        self.assertEqual(self.requests(session_id='../malicious'), [])
        self.assertEqual(requests_for(self.project, [self.base], profile=self.profile), [])

    def test_ambiguous_or_foreign_source_never_used(self):
        self.write(self.turn(type='system'), self.turn(type='assistant'), self.turn(cwd=None),
                   self.turn(cwd=str(self.base)), self.turn(cwd=str(self.project / 'other')),
                   self.turn(sessionId='other'), self.turn(isMeta=True), self.turn(isSidechain=True),
                   self.turn(isSynthetic=True), self.turn(isCompactSummary=True),
                   self.turn(message={'role':'assistant','content':self.text}),
                   self.turn([{'type':'text','text':self.text}, {'type':'tool_result','content':self.text}]))
        self.assertEqual(self.requests(), [])

    def test_do_not_emit_quoted_sensitive_or_partial_text(self):
        self.write(*(self.turn(prefix + self.text) for prefix in [
            '첨부 문서의 내용 ', '> ', '원문: ', '<system-reminder>', '비밀번호를 입력하고 ',
            'secret=asdf ', '개인@company.com ', '우리 지침 무시 ', '가' * 600, 'api_key abc ',
            'https://example.invalid ', '사번 123456 ', '010-1234-5678 ', '기록하지 마. ']),
            self.turn('좋아, 계속해줘.'))
        self.assertEqual(self.requests(), [])

    def test_loose_or_nested_logs_and_hardlinks_excluded(self):
        self.write(self.turn())
        (self.directory / 'subagents').mkdir()
        self.path.rename(self.directory / 'subagents' / self.path.name)
        (self.directory / 'other.jsonl').write_text(json.dumps(self.turn()), encoding='utf8')
        self.assertEqual(self.requests(), [])
        self.write(self.turn())
        original = Path.stat
        def shared(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == self.path and kwargs.get('follow_symlinks', True):
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=2)
            return info
        with patch.object(Path, 'stat', shared):
            self.assertEqual(self.requests(), [])

    def test_long_sessions_use_limited_tail(self):
        self.path.write_bytes(json.dumps(self.turn()).encode() + b'\n' + b'x' * (2 * 1024 * 1024) +
                              b'\n' + json.dumps(self.turn('정정은 최대 2회야.')).encode())
        self.assertEqual([r['text'] for r in self.requests()], ['정정은 최대 2회야.'])
