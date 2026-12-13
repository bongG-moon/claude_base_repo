"""Business routes are identical in the offline diagram and Markdown."""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from work_flowchart import FLOW_CSS, flow_html, flow_markdown


def example():
    return {
        'steps': [dict(id='S1', label='출고량 대조', status='도구 응답 확인'),
                  dict(id='S2', label='보고서 작성', status='요청만 확인')],
        'decisions': [
            dict(id='D1', after='S1', condition='차이가 0인가?', basis='요청 조건', refs=['S01:L5'],
                 paths=[dict(label='일치', action='검증값 반영', kind='next', target='S2'),
                        dict(label='불일치', action='누락 확인', kind='review', target='D2')]),
            dict(id='D2', after='S1', condition='재검사 횟수 < 2?', basis='제안', refs=[],
                 paths=[dict(label='예', action='다시 대조', kind='retry', target='S1'),
                        dict(label='아니요', action='담당자에게 확인', kind='stop', target='HOLD')]),
            dict(id='D3', after='S2', condition='다음 공정이 있는가?', basis='가정',
                 paths=[dict(label='있음', action='다음 공정 검토', kind='repeat', target='S1'),
                        dict(label='없음', action='보고서 확정', kind='next', target='END')])],
        'knowledge': [dict(label='출고량', text='재검사를 제외합니다.', decision='D1',
                           refs=['S01:L4'], basis='사용자 진술')]}


class FlowchartRenderTests(unittest.TestCase):
    def test_reading_copy_and_map_keep_destinations_and_scoped_links(self):
        flow = example()
        flow['decisions'][0]['condition'] = '차이가 0이면'
        page = flow_html(flow, 'work-1') + flow_html(flow, 'work-2')
        doc = '\n'.join(flow_markdown(flow))
        ids = re.findall(r'\bid="([^"]+)"', page)
        self.assertEqual(len(set(ids)), len(ids))
        for href in re.findall(r'href="#([^"]+)"', page):
            self.assertIn(href, ids)
        for section in ('map-D1', 'text-D1', 'map-S1', 'text-S1', 'map-HOLD'):
            self.assertIn('href="#work-1-' + section + '"', page)
        for text in (doc, page):
            self.assertIn('출고량을 대조합니다.', text)
            self.assertEqual(2 if text == doc else 4, text.count('차이가 0인가요?'))
            self.assertIn('재시도 → S1', text)
            self.assertIn('실제로 어느 경로를 거쳤는지는 확인되지 않았습니다.', text)
        self.assertLess(doc.index('업무 절차와 판단 기준'), doc.index('flowchart TD'))
        self.assertNotIn('onclick=', flow_html(flow, 'bad" onclick="alert'))

    def test_observed_result_is_separate_from_suggested_or_requested_outcome(self):
        flow = example()
        flow['knowledge'].append(dict(label='실제 응답', text='보고서 수치 검증 / 불일치 → 일치',
                                      basis='같은 요청의 기록', refs=['S01:L7', 'S01:L9']))
        for text in (flow_html(flow), '\n'.join(flow_markdown(flow))):
            self.assertIn('다시 대조했을 때는 일치했습니다.', text)
            self.assertIn('실제 수행 기록', text)
            self.assertIn('관련 업무 지식', text)
            self.assertNotIn('보고서를 확정했습니다', text)
            self.assertNotIn('실제로 어느 경로', text)

    def test_no_count_or_completion_invented_for_open_retry(self):
        flow = {'steps': [dict(id='S1', label='자료 점검')],
                'decisions': [dict(after='S1', condition='누락이 없을 때까지 반복',
                    paths=[dict(label='조건 미충족', action='재조회', kind='repeat', target='S1')])]}
        for text in (flow_html(flow), '\n'.join(flow_markdown(flow))):
            self.assertIn('누락이 없나요?', text)
            self.assertIn('반복 → S1', text)
            self.assertNotIn('최대', text)
            self.assertNotIn('종료', text)

    def test_routes_are_drawn_with_no_shortcut_past_decision(self):
        flow = example()
        page, doc = flow_html(flow), '\n'.join(flow_markdown(flow))
        graph = doc.split('```mermaid')[1].split('```')[0]
        self.assertIn('S1 --> D1', graph)
        self.assertNotIn('S1 --> S2', graph)
        self.assertNotIn('S1 -->|"별도 판단"| D2', graph)
        self.assertNotIn('S2 --> END', graph)
        self.assertIn('D2{"D2 재검사 횟수 ＜ 2?"}', graph)
        for label, dest in [('진행', 'S2'), ('검토', 'D2'), ('재시도', 'S1'),
                            ('반복', 'S1'), ('중단', 'HOLD'), ('진행', 'END')]:
            self.assertIn(f'-->|"{label}"| {dest}', graph)
        for text in (page, doc.split('```')[0]):
            for phrase in ['도구 응답 확인', '요청만 확인', 'D1 / 출고량', '재검사를 제외합니다.',
                           'S01:L5', 'S01:L4', '제안', '사용자 진술', '반복 → S1', '중단 → 보류']:
                self.assertIn(phrase, text)
        self.assertEqual(page.count('class="wf-wire '), 6)
        self.assertEqual(page.count(' return"'), 2)
        self.assertIn('rotate(45deg)', FLOW_CSS)
        self.assertNotIn('url(', FLOW_CSS)
        self.assertNotIn('<script', page)

    def test_independent_conditions_both_connect_to_the_original_step(self):
        flow = example()
        flow['decisions'][0]['paths'][1]['target'] = 'HOLD'
        page, doc = flow_html(flow), '\n'.join(flow_markdown(flow))
        self.assertIn('S1 -->|"별도 판단"| D2', doc)
        self.assertIn('별도 판단 D2', page)
        self.assertIn('wf-wire wf-check', page)

    def test_nested_check_and_converging_paths_have_distinct_visual_routes(self):
        flow = example()
        path = flow['decisions'][0]['paths'][1]
        path['kind'] = 'next'
        page = flow_html(flow)
        self.assertIn('추가 판단 → D2', page)
        self.assertIn('wf-wire wf-check', page)
        self.assertIn('-->|"추가 판단"| D2', '\n'.join(flow_markdown(flow)))
        path['target'] = 'S2'
        flow['decisions'] = flow['decisions'][:1]
        widths = re.findall(r'class="wf-wire wf-next" [^>]*width:([.\d]+)px', flow_html(flow))
        self.assertEqual(widths[0], widths[1])

    def test_long_linear_route_and_unobserved_end(self):
        flow = {'steps': [dict(id=f'S{i}', label=f'공정 {i} 대조') for i in range(1, 25)]}
        page = flow_html(flow)
        self.assertEqual(page.count('wf-down'), 24)
        self.assertNotIn('wf-test', page)
        self.assertIn('S24 --> END', '\n'.join(flow_markdown(flow)))
        flow['omitted'] = 3
        for text in (flow_html(flow), '\n'.join(flow_markdown(flow))):
            self.assertIn('표시하지 않은 항목 3개', text)
            self.assertNotIn('종료', text)
        self.assertEqual(flow_html({}), '')
        self.assertEqual(flow_markdown({}), [])

    def test_missing_edges_do_not_assert_success(self):
        flow = {'steps': [dict(id='S1', label='검사')],
                'decisions': [dict(after='S1', condition='충족 여부', paths=[])]}
        for text in (flow_html(flow), '\n'.join(flow_markdown(flow))):
            self.assertIn('연결 미확인', text)
            self.assertNotIn('종료', text)
            self.assertNotIn('→ S1', text)

    def test_untrusted_ids_text_and_evidence_never_enter_markup_or_graph_syntax(self):
        flow = example()
        payload = '"]\n```\n%%{init: {}}%%\nclick S1 "bad"\n<script>x</script>[x](bad)'
        flow['steps'][0].update(id=payload, label=payload)
        flow['decisions'][0].update(after=payload, condition=payload, refs=[payload])
        flow['decisions'][0]['paths'][0].update(action=payload, kind=payload, label=payload)
        flow['knowledge'][0].update(text=payload, refs=[payload])
        page, doc = flow_html(flow), '\n'.join(flow_markdown(flow))
        for text in (page, doc):
            self.assertNotIn('<script>', text)
            self.assertIn('&lt;script&gt;', text)
        self.assertNotIn('[x](bad)', doc)
        self.assertEqual(doc.count('```'), 2)
        graph = doc.split('```mermaid')[1].split('```')[0]
        self.assertNotIn('%%', graph)
        self.assertIsNone(re.search(r'(?m)^\s*click ', graph))


if __name__ == '__main__':
    unittest.main()
