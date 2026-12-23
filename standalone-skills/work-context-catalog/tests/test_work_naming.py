"""Isolated purpose review, including model errors, without a model client or a real profile."""
from contextlib import chdir, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import work_catalog as cli
import work_naming as names
from work_candidates import extract_candidates
from work_project_summary import project_summary


class WorkNames(unittest.TestCase):
    def test_title_is_a_reviewed_subject_not_a_raw_command(self):
        page = {'P01': {'W01':'S03:L1 주간 매출 비교 보고서 작성', 'W02':'S03:L4 오류 수정 후 다시 실행'},
                'P02': {'W03':'S01:L3 교육 안내서 작성'}}
        ok = 'W02,W01|주간 매출 비교 보고서 작성\nW03|교육 안내서 작성'
        self.assertEqual(len(names._parse(page, ok)), 2)
        for bad in ('W01|?', 'W01,W02,W03|주간 매출 비교', 'W01,W02|?\nW03,W03|?',
                    'W99|?\n'+ok, 'W01|?\n'+ok, ok.replace('매출', '부품').replace('주간','재고').replace('비교','단가'),
                    ok.replace('매출', '매출 작성해줘'), ok.replace('매출','매출 완료'),
                    ok.replace('매출', '매출 C:/test'), ok.replace('매출', '매출 API_KEY abc')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                names._parse(page, bad)
        self.assertEqual(len(names._parse(page, 'W01,W02|?\nW03|?')), 3)
        page['P01']['W02'] = 'S03:L4 새 업무 구내식당 메뉴 집계'
        with self.assertRaisesRegex(ValueError, '다른 업무'):
            names._parse(page, ok)

    def test_compact_pages_never_split_projects_or_review_original_worksheet_names(self):
        projects = [{'id':'P00', 'works':[{'id':'W00','title':'작업 위치 미확인'}]}]
        for p in range(1, 8):
            works = [dict(id=f'W{p}{i:02}', _hints={'긴 업무명 ' * 40: 'S01:L1'}, _sessions=['S01'],
                          actions=[dict(label='기밀 SECRET=abc', basis='request')]) for i in range(30)]
            works.append(dict(id='sheet', title='승인된 업무서'))
            projects.append(dict(id=f'P{p:02}', works=works))
        pages = names.packets(dict(projects=projects))
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(len(names._json(p)) <= names._MAX_PACKET for p in pages))
        self.assertEqual([len(r) for p in pages for r in p.values()], [30]*7)
        self.assertNotIn('SECRET', names._json(pages))
        self.assertNotIn('sheet', names._json(pages))

    def test_credentials_and_permissions_are_not_naming_or_preference_hints(self):
        for text in ['인증 토큰 abcdefgh', '회의자료 C:/private/notes.md', 'https://example.com', '비밀번호가 있는 파일']:
            self.assertEqual(names.purpose_hint(text, cli.clean), ('',''))
        self.assertFalse(extract_candidates('마우스 사용 항상 허용하는 방식으로 수정하고 녹화를 반복해줘.'))
        self.assertTrue(extract_candidates('앞으로 요약 보고서는 항상 결론부터 보여 줘.'))

    def test_purpose_precedes_recording_without_becoming_a_separate_job(self):
        sid = 'b15d5a9c-a47b-4cce-82aa-1516712ef050'
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, chdir(tmp):
            logs = Path('logs')
            logs.mkdir()
            with (logs/(sid+'.jsonl')).open('w',encoding='utf8') as log:
                for text in ['이번 업무는 협력사별 납기 지연 사유야.', '마우스 사용 항상 허용하는 방식으로 수정해줘.',
                             '중단 기록을 정리하고 이번 달 COMMENT를 수집해줘.', '방금 녹화한 내용 테스트해줘.',
                             '별개 업무야. 신입 교육 신청 명단을 조회하고 인원별 보고서를 작성해줘.']:
                    print(json.dumps(dict(type='user',sessionId=sid,cwd=tmp,message=dict(role='user',content=text))),file=log)
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.main(['--no-auto-sessions','--profile-root','logs','--review-names']),0)
            review = json.loads(buf.getvalue())
            self.assertNotIn(tmp, buf.getvalue())
            page, = review['evidence'].values()
            self.assertEqual(len(page),4)
            first, *others, last = page
            self.assertIn('협력사별 납기 지연',page[first])
            self.assertNotIn('협력사',page[last])
            self.assertIn('새 업무',page[last])
            answer = ','.join([first,*others])+'|협력사별 납기 지연 사유 수집 자동화 녹화 및 테스트\n'+last+'|신입 교육 신청 인원별 보고서 작성'
            buf = StringIO()
            with redirect_stdout(buf), patch('sys.stdin',StringIO(answer)):
                self.assertEqual(cli.main(review['next'].split()),0)
            final = json.loads(buf.getvalue())
            self.assertEqual(final['process_count'], 2)
            self.assertEqual(final['memory_candidates'], 0)
            self.assertTrue(final['work_examples'][0].startswith('협력사별 납기 지연'))

    def test_independent_routes_and_note_links_remain_with_merged_work(self):
        def row(wid, sid, title):
            return dict(id=wid, _sessions=[sid], title=title, tools=['Read'], request_count=1,
                        candidates=[wid], actions=[dict(label=title)], preference_basis={wid:'같은 요청'},
                        flows=[dict(steps=[dict(label=title)],decisions=[dict(id=sid)])],
                        sop=dict(steps=[dict(action=title)]), sequence=['조회'])
        project = dict(id='P45', works=[row('W01','S01','월별 장비 DOWN COMMENT 분석'),
                                         row('W02','S02','중단 기록 정리 및 COMMENT 수집'),
                                         row('W03','S01','요청대로 진행')])
        action = dict(label='마우스 승인 확인',links=[['P45','W01'],['P45','W02']])
        data = dict(projects=[project],activities=[action],focus_activities=[action],activity_filtered=0)
        title = '장비 DOWN COMMENT 분석 자동화 녹화 및 테스트'
        counts = names.apply_groups(data, [(['W01','W02'],title), (['W03'],'?')])
        view = project_summary(project)
        self.assertEqual(view['label'], f'P45({title})')
        self.assertEqual(counts, dict(reviewed=3, groups=1, uncertain=1))
        self.assertEqual(len(view['other']), 1)
        work, = view['processes']
        self.assertEqual([c['decisions'][0]['id'] for c in work['flows']], ['S01','S02'])
        self.assertEqual(set(work['preference_basis']), {'W01','W02'})
        self.assertEqual(work['sessions'], 2)
        self.assertIn('2개 세션', work['sop']['trigger'])
        self.assertEqual(data['focus_activities'], [])
        self.assertEqual(action['links'], [['P45',work['id']]])

    def test_multiple_review_pages_reject_stale_or_incomplete_input(self):
        def run(args, answer=''):
            buf = StringIO()
            with redirect_stdout(buf), patch('sys.stdin',StringIO(answer)):
                code = cli.main(args)
            return code, json.loads(buf.getvalue())

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, chdir(tmp):
            for i in (1,2):
                sid = f'0000000{i}-c75b-44c4-82aa-1516712ef050'
                folder = Path('logs') / str(i)
                folder.mkdir(parents=True)
                item = dict(type='user',sessionId=sid,cwd=str(Path.cwd() / str(i)),
                            message=dict(role='user',content='도서 대출 현황을 조회하고 보고서를 작성해줘.'))
                (folder / f'{sid}.jsonl').write_text(json.dumps(item)+'\n',encoding='utf8')
            with patch.object(names,'_MAX_PACKET', 1):
                code, response = run(['--no-auto-sessions','--profile-root','logs','--review-names','--output','out'])
            self.assertEqual(response['remaining'], 2)
            args = response['next'].split()
            with patch.dict('os.environ', CLAUDE_CONFIG_DIR='different-scope'):
                self.assertEqual(run(args)[0],2)
            self.assertIn('correction', run(args, 'W99|?')[1])
            self.assertFalse(Path('out').exists())
            self.assertEqual(run(['name-work','../..'])[0], 2)
            with patch.object(cli, 'Collector', side_effect=AssertionError):
                for remaining in (2,1):
                    self.assertEqual(response['remaining'], remaining)
                    wid, = next(iter(response['evidence'].values()))
                    code, response = run(response['next'].split(), wid+'|도서 대출 현황 보고서 작성')
                    self.assertEqual(code,0)
            self.assertEqual(response['naming']['groups'],2)
            self.assertEqual(response['status'],'created')
            self.assertEqual(sorted(p.suffix for p in Path('out').iterdir()), ['.html','.md'])
            self.assertFalse(list(Path.cwd().rglob('.work-names-*.tmp')))
            self.assertEqual(run(args)[0], 2)
