"""One route model for the offline HTML diagram and portable Markdown."""
from html import escape
import re

from work_procedure import case_summary, prose_blocks, question


KINDS = {'next': '진행', 'retry': '재시도', 'repeat': '반복', 'stop': '중단', 'review': '검토',
         'check': '추가 판단'}
EXITS = {'END': '종료', 'HOLD': '보류'}


def _text(value):
    return ' '.join(str(value or '').split())


def _e(value):
    return escape(_text(value))


def _md(value):
    return re.sub(r'([\\`*_{}\[\]|~])', r'\\\1', _e(value))


def _diagram(value):
    # Only prose inside quoted labels. Never accept directives, HTML or link syntax.
    label = _text(value).translate(str.maketrans('<>％', '＜＞%')).replace('%%', '％％')
    return re.sub(r'[^\w .,/()＋+?!%％:=＜＞≤≥≠±×÷-]', ' ', label).strip() or '미확인'


def _source(item):
    refs = ', '.join(_text(ref) for ref in item.get('refs', []) if ref)
    return (_text(item.get('basis')) or '근거 구분 미확인') + (' / 근거 ' + refs if refs else '')


def _graph(flow):
    """Place routes directly after the decision. Only an unbranched step falls through."""
    rows, exits, grouped = [], set(), {}
    steps, choices = flow.get('steps', []), flow.get('decisions', [])
    keys = [f'S{i}' for i in range(1, len(steps) + 1)]
    step_ids = {step.get('id', k): k for k, step in zip(keys, steps)}
    tests = {}
    for i, d in enumerate(choices, 1):
        if d.get('after') in step_ids:
            original = d.get('id', f'D{i}')
            # An audit may start at D2 when D1 was never requested. Never relabel it as D1.
            display = original if flow.get('audited') and re.fullmatch(r'D[1-9]\d?', str(original)) else f'D{i}'
            tests[original] = display
            grouped.setdefault(step_ids[d['after']], []).append((display, d))
    ids = {**step_ids, **tests, **{k: k for k in EXITS}}
    for i, (key, step) in enumerate(zip(keys, steps)):
        checks = grouped.get(key, [])
        target = checks[0][0] if checks else keys[i+1] if i+1 < len(keys) else 'END'
        if target == 'END' and flow.get('omitted'):
            target = ''
        note = step.get('status') or '수행 미확인'
        if step.get('refs'):
            note += ' / 근거 ' + ', '.join(map(str, step['refs']))
        full = step.get('label') or '동작 미확인'
        short = re.split(r'(?<=다\.)\s+', full, maxsplit=1)[0] if step.get('status') == '업무서 기준' else full
        rows.append(dict(id=key, type='step', label=full, diagram_label=short,
                         note=note, to=target, observed=flow.get('lane') == 'observed'))
        exits.add(target)
        for decision_id, decision in checks:
            raw = decision.get('condition') or '조건 미확인'
            observed = flow.get('lane') == 'observed' or decision.get('basis') == '같은 요청에서 관찰'
            label = question(raw) if not observed else raw
            rows.append(dict(id=decision_id, type='test', label=label, original=decision.get('id', decision_id),
                             note=_source(decision), to='', observed=observed))
            paths = decision.get('paths') or [{}]
            for n, path in enumerate(paths):
                kind = path.get('kind')
                if kind not in KINDS:
                    kind = 'review'
                target = ids.get(path.get('target'), '')
                if kind == 'next' and target.startswith('D'):
                    kind = 'check'
                exits.add(target)
                answer = path.get('label') or '분기 미확인'
                if answer == '해당' and label != raw and raw.endswith('면'):
                    answer = raw
                rows.append(dict(id='R' + str(len(rows)), type='path', label=path.get('action') or '조치 미확인',
                                 note=answer, kind=kind, origin=decision_id, refs=path.get('refs', []),
                                 last=n == len(paths)-1, to=target))
    for key, title in EXITS.items():
        if key in exits:
            rows.append(dict(id=key, type='exit', label=title, note='', to=''))
    # A second check may be an independent condition, or reached only via an explicit path.
    routed = {r['to'] for r in rows if r['type'] == 'path'}
    for row in rows:
        row['parallel'] = [key for key, _ in grouped.get(row['id'], [])[1:] if key not in routed]
    return rows, [(tests.get(item.get('decision'), ''), item) for item in flow.get('knowledge', [])]


def _destination(row):
    key = row['to']
    return KINDS[row['kind']] + (' → ' + EXITS.get(key, key) if key else ' / 연결 미확인')


def _omitted(flow):
    return '표시하지 않은 항목 ' + _text(flow['omitted']) + '개가 있습니다.' if flow.get('omitted') else ''


def _groups(knowledge):
    def category(item):
        if item.get('label') == '실제 응답':
            return 'record'
        return 'advice' if item.get('basis') == '검토 제안' else 'knowledge'
    for heading, labels in [('관련 업무 지식', 'knowledge'), ('실제 수행 기록', 'record'), ('추가 확인 제안', 'advice')]:
        items = [(link, item) for link, item in knowledge if category(item) == labels]
        if items:
            yield heading, labels, items


def _reading(row):
    return {'한도 미만': '한도가 남아 있으면', '한도 소진': '한도를 소진하면',
            '조건 충족': '조건을 충족하면', '조건 미충족': '충족하지 않으면'}.get(row['note'], row['note'])


def _ref_note(row):
    return ' / 근거 ' + ', '.join(map(str, row['refs'])) if row.get('refs') else ''


def flow_markdown(flow):
    rows, knowledge = _graph(flow)
    if not rows:
        return []
    graph, plain = ['**업무 흐름도**', '', '```mermaid', 'flowchart TD'], ['**업무 절차와 판단 기준**', '']
    if summary := case_summary(flow):
        plain[:0] = ['**기록 요약** ' + _md(summary), '']
    for block in prose_blocks(rows):
        row = block['row']
        route = ' → ' + EXITS.get(row['to'], row['to']) if row['to'] else ''
        if row['parallel']:
            route += ' / 별도 판단 ' + ', '.join(row['parallel'])
        plain.append(f'- **{row["id"]}** {_md(block["title"])} / {_md(row["note"])}{route}')
        for path, text in block['paths']:
            plain.append(f'  - **{_md(_reading(path))}** {_md(text)} / {_destination(path)}{_md(_ref_note(path))}')
    for row in rows:
        key, role, target = row['id'], row['type'], row['to']
        title = _diagram(row.get('diagram_label', row['label']))
        if role == 'exit':
            graph.append(f'    {key}(["{title}"])')
        elif role == 'path':
            graph.append(f'    {row["origin"]} -->|"{_diagram(row["note"])}"| {key}["{title}"]')
        else:
            left, right = ('{', '}') if role == 'test' else ('[', ']')
            graph.append(f'    {key}{left}"{key} {title}"{right}')
        if target:
            edge = f'|"{KINDS[row["kind"]]}"|' if role == 'path' else ''
            graph.append(f'    {key} -->{edge} {target}')
        graph.extend(f'    {key} -->|"별도 판단"| {test}' for test in row['parallel'])
    for heading, _, items in _groups(knowledge):
        plain += ['', '**' + heading + '**', '']
        for link, item in items:
            plain.append(f'- **{link + " / " if link else ""}{_md(item.get("label"))}** '
                         f'{_md(item.get("text"))} / {_md(_source(item))}')
    if _omitted(flow):
        plain.extend(['', _md(_omitted(flow))])
    return plain + [''] + graph + ['```', '']


def _wires(rows):
    """Route outer wires on non-overlapping lanes. Their heights follow the CSS grid rows."""
    positions = {row['id']: i for i, row in enumerate(rows, 1)}
    edges, tracks, lanes = [], [], []
    for i, row in enumerate(rows, 1):
        if row['type'] == 'path' and row['to']:
            j = positions[row['to']]
            edges.append((min(i, j), max(i, j), row['kind'], j < i))
        edges.extend((i, positions[key], 'check', False) for key in row['parallel'])
    # Nest short routes inside long ones. Paths converging on one destination share a rail.
    for a, b, kind, back in sorted(edges, key=lambda edge: (edge[3], edge[1] - edge[0])):
        destination = (a if back else b, kind, back)
        lane = next((n for n, track in enumerate(tracks)
                     if all(y < a or b < x or dest == destination for x, y, dest in track)), len(tracks))
        if lane == len(tracks):
            tracks.append([])
        tracks[lane].append((a, b, destination))
        lanes.append((a, b, kind, ' return' if back else '', lane))
    gap = min(10, 40 / max(1, len(tracks)-1))
    wires = ''.join(f'<div aria-hidden="true" class="wf-wire wf-{kind}{side}" '
                    f'style="grid-row:{a}/{b};width:{14+lane*gap:.1f}px"></div>'
                    for a, b, kind, side, lane in lanes)
    return wires, (14 + (len(tracks)-1)*gap if tracks else 0)


def _guide(rows, knowledge, prefix, evidence=None, excerpts=None):
    parts = ['<div class="wf-guide"><div class="wf-heading">업무 절차와 판단 기준</div><ol>']
    for block in prose_blocks(rows):
        row = block['row']
        code = row['id']
        ref = (f' id="{prefix}-text-{code}" tabindex="-1"' if prefix else '')
        badge = (f'<a href="#{prefix}-map-{code}" aria-label="{code} 순서도 보기">{code}</a>'
                 if prefix else code)
        parts.append(f'<li{ref}><span class="wf-key">{badge}</span><div><strong>{_e(block["title"])}</strong>')
        if row['type']=='test' and prefix and evidence is not None:
            linked = evidence.get(row['original'])
            if excerpts and row['original'] in excerpts:
                parts.append('<div class="case-excerpt">' + excerpts[row['original']] + '</div>')
            if linked and linked[0] != f'{prefix}-text-{code}':
                parts.append(f'<small><a class="wf-inspect" href="#{_e(linked[0])}">요청과 구현 보기 / {_e(linked[1])}</a></small>')
            elif not linked:
                parts.append('<small>이 판단에 연결된 코드와 수식이 없습니다.</small>')
        if row['parallel']:
            parts.append('<small>별도 판단 ' + ', '.join(row['parallel']) + '</small>')
        for path, text in block['paths']:
            target = path['to']
            dest = _destination(path)
            if prefix and target:
                dest = f'<a href="#{prefix}-map-{target}">{dest}</a>'
            parts.append(f'<p class="wf-{path["kind"]}"><span>{_e(_reading(path))}</span> {_e(text)} '
                         f'<small>{dest}{_e(_ref_note(path))}</small></p>')
        parts.append('</div></li>')
    parts.append('</ol>')
    for heading, kind, items in _groups(knowledge):
        parts.append(f'<aside class="wf-knowledge wf-{kind}-group"><strong>{heading}</strong>')
        for link, item in items:
            parts.append('<div><strong>' + (link + ' / ' if link else '') + _e(item.get('label'))
                         + '</strong> ' + _e(item.get('text')) + '<small>' + _e(_source(item)) + '</small></div>')
        parts.append('</aside>')
    return ''.join(parts) + '</div>'


def flow_html(flow, prefix='', *, evidence=None, panels='', excerpts=None):
    rows, knowledge = _graph(flow)
    if not rows:
        return ''
    wires, gutter = _wires(rows)
    prefix = prefix if re.fullmatch(r'[a-z][a-z0-9-]*', prefix) else ''
    summary = case_summary(flow)
    guide = _guide(rows, knowledge, prefix, evidence, excerpts)
    parts = ['<div class="wf-summary"><strong>기록 요약</strong> ' + _e(summary) + '</div>' if summary else '',
             '<div class="wf-pair review-pair">' if panels else '<div class="wf-pair">',
             '' if panels else guide,
             '<figure class="wf-chart" aria-label="업무 흐름도"><figcaption>업무 흐름도</figcaption>',
             f'<div class="wf-grid" role="list" style="padding-right:{gutter}px">']
    incoming = ''
    for i, row in enumerate(rows, 1):
        key, role = row['id'], row['type']
        title, note = _e(row.get('diagram_label', row['label'])), _e(row['note'])
        style = 'wf-' + role + (' wf-down' if incoming == key else '')
        if role == 'path':
            style += ' wf-' + row['kind'] + (' wf-last' if row['last'] else '')
            content = f'<em>{note}</em><div>{title}</div><strong>{_destination(row)}</strong>'
        elif role == 'exit':
            content = title
        else:
            if row['parallel']:
                note += ' / 별도 판단 ' + ', '.join(row['parallel'])
            badge = (f'<a href="#{prefix}-text-{key}" aria-label="{key} 절차 설명 보기">{key}</a>'
                     if prefix else key)
            content = f'<em>{badge}</em><div><strong>{title}</strong><small>{note}</small></div>'
            if role == 'test' and evidence is not None and prefix:
                linked = evidence.get(row['original'])
                target, status, state = linked or (f'{prefix}-text-{key}', '절차 근거만 확인', 'unknown')
                style += ' wf-select status-' + state
                content = (f'<em>{key}</em><div><a class="wf-open" href="#{_e(target)}">'
                           f'<strong>{title}</strong><span>{_e(status)}  ›</span></a>'
                           f'<small>{note}</small></div>')
        ref = f' id="{prefix}-map-{key}" tabindex="-1"' if prefix and role != 'path' else ''
        parts.append(f'<div class="{style}"{ref} role="listitem" style="grid-row:{i}">{content}</div>')
        incoming = row['to'] if role == 'step' else ''
    parts += [wires, '</div>']
    if _omitted(flow):
        parts.append('<small>' + _e(_omitted(flow)) + '</small>')
    parts.extend(['</figure>', panels, '</div>'])
    if panels:
        parts.extend(['<details class="review-guide"><summary>절차 설명과 관련 지식</summary>', guide, '</details>'])
    return ''.join(parts)


FLOW_CSS = r"""
.wf-summary{padding:10px 14px;background:#f5f6fb;border-radius:7px;margin-top:12px;font-size:14px;line-height:1.6;word-break:keep-all;overflow-wrap:anywhere;color:#373e5e}
.map-tree .wf-summary strong{font-size:14px;margin-right:8px;color:#514290}
.wf-pair{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,3fr);align-items:start;gap:28px;margin:18px 0 6px}
.wf-pair>*{min-width:0}
.wf-pair a{color:inherit;text-decoration:none;text-underline-offset:3px}
.wf-pair a:hover,.wf-pair a:focus-visible{text-decoration:underline}
.wf-pair a:focus-visible{outline:2px solid currentColor;outline-offset:1px}
.wf-pair [tabindex]{scroll-margin-block:100px}
.wf-pair [tabindex]:target{outline:3px solid #8276de;outline-offset:3px;border-radius:6px;background:#f5f3ff}
.wf-guide{font-size:15px;line-height:1.6;color:#242743;overflow-wrap:anywhere;word-break:keep-all}
.wf-heading{font-size:16px;font-weight:700;margin-bottom:10px}
.wf-guide ol{margin:0;padding:0;list-style:none}
.wf-guide ol>li{display:grid;grid-template-columns:32px minmax(0,1fr);gap:10px;padding:13px 0;border-top:1px solid #e0e3ef;break-inside:avoid}
.wf-guide ol>li strong{font-size:15px}
.wf-key{background:#efedff;color:#514290;align-self:start;text-align:center;border-radius:5px;font-size:13px;font-weight:700}
.wf-key a,.wf-grid em a{display:block;padding:3px 0}
.wf-guide li p{color:#292d42;margin:8px 0 0;font-size:14px}
.wf-guide li p>span{color:var(--route);font-weight:700}
.wf-guide small{display:block;color:#5b6075;font-size:13px;line-height:1.5}
.wf-guide p small{color:var(--route);display:inline-block;margin-left:3px;font-weight:600}
.wf-guide p small a{text-decoration:underline;text-decoration-color:color-mix(in srgb,currentColor 40%,transparent)}
.wf-guide .wf-knowledge{margin:10px 0 0;font-size:14px;border-radius:0 7px 7px 0}
.wf-guide .wf-knowledge strong{font-size:14px}
.wf-guide .wf-record-group{color:#253668;background:#f2f5ff;border-color:#637dc1}
.wf-guide .wf-advice-group{color:#494957;background:#f5f6fa;border-color:#989ab1}
.wf-guide .wf-record-group>div{border-color:#c4d0ee}
.wf-guide .wf-advice-group>div{border-color:#d1d4dd}
.wf-guide aside small{margin-top:3px}
.wf-pair .wf-chart{margin:0}
@media(max-width:1000px){.wf-pair{grid-template-columns:minmax(0,1fr);gap:20px}}
@media(min-width:1001px){.wf-pair .wf-guide{border-right:1px solid #dedfed;padding-right:22px}}
@media print{.wf-pair{display:block}.wf-pair .wf-chart{margin-top:18px}}
.wf-chart{margin:14px 0;line-height:1.55;font-size:14px;overflow-wrap:anywhere;word-break:keep-all;color:#292d42;--wire:#777591}
.wf-chart figcaption{font-size:16px;font-weight:700;margin:0 0 10px}
.wf-chart strong{font-size:15px}.wf-chart small{display:block;font-size:13px;color:#545c74;line-height:1.55;margin-top:3px}
.wf-grid{display:grid;grid-template-columns:minmax(0,1fr);row-gap:18px;margin:0 2px 10px 0}
.wf-grid>div{position:relative;grid-column:1;box-sizing:border-box;min-width:0;break-inside:avoid}
.wf-step,.wf-test,.wf-path,.wf-exit{background:white;border:1px solid #bab9d7;border-radius:9px;padding:10px 12px}
.wf-step,.wf-test{display:grid;grid-template-columns:38px minmax(0,1fr);align-items:center;gap:10px}
.wf-grid em{font-size:13px;font-style:normal;font-weight:700;text-align:center;color:#514290}
.wf-step em{border-radius:6px;padding:4px 0;background:#f0effc}
.wf-test{background:#f6f5ff;border-color:#9990d2}
.wf-test em{position:relative;isolation:isolate;color:white}
.wf-test em:before{content:"";position:absolute;inset:50% auto auto 50%;width:32px;height:32px;border-radius:4px;transform:translate(-50%,-50%) rotate(45deg);background:#574caa;z-index:-1}
.wf-down:before{content:"";position:absolute;left:50%;top:-19px;transform:translateX(-50%);height:18px;width:12px;background:var(--wire);clip-path:polygon(42% 0,58% 0,58% 58%,100% 58%,50% 100%,0 58%,42% 58%)}
.wf-check{--route:#574caa;--tint:#efedff}.wf-next{--route:#116658;--tint:#e4f5ef}.wf-stop,.wf-review{--route:#854407;--tint:#fff2da}.wf-retry,.wf-repeat{--route:#9e3658;--tint:#fcebf1}
.wf-path{display:flex;gap:5px 10px;flex-wrap:wrap;align-items:center;margin-left:30px;border-color:#dcdee9;border-left:3px solid var(--route)}
.wf-path em,.wf-path strong{font-size:13px;color:var(--route)}.wf-path>div{flex:1 1 8em}
.wf-path strong{border-radius:5px;background:var(--tint);padding:2px 7px}
.wf-path:before,.wf-path:after{content:"";position:absolute;left:-22px;background:var(--wire)}
.wf-path:before{top:-20px;bottom:-1px;width:2px}.wf-path.wf-last:before{height:42px}
.wf-path:after{top:15px;width:19px;height:12px;clip-path:polygon(0 42%,60% 42%,60% 0,100% 50%,60% 100%,60% 58%,0 58%)}
.wf-wire{pointer-events:none;left:100%;margin:21px 0 -39px;border:2px solid var(--route);border-left:0;border-radius:0 8px 8px 0;z-index:1}
.wf-wire:before{content:"";position:absolute;left:0;bottom:-6px;border:5px solid transparent;border-right:8px solid var(--route);border-left:0}
.wf-wire.return:before{top:-6px;bottom:auto}.wf-wire.return{border-style:dashed;border-left:none}
.wf-exit{text-align:center;background:#f5f6f9;border-radius:22px;font-weight:700;padding:7px}
.wf-knowledge{background:#edf7f4;border-left:3px solid #248370;padding:10px 12px;color:#154f47}
.wf-knowledge>div{border-top:1px solid #c8e2da;margin-top:6px;padding-top:6px;break-inside:avoid}
@media(max-width:720px){.wf-step,.wf-test,.wf-path{padding:9px 8px}.wf-path{margin-left:23px;display:grid;grid-template-columns:minmax(0,1fr) fit-content(55%);gap:4px 6px}.wf-path>div{grid-area:2/1/3/-1}.wf-path em{text-align:left}.wf-path strong{grid-area:1/2;font-size:13px;padding:2px 5px}}
@media print{.wf-chart,.wf-grid{print-color-adjust:exact;break-inside:auto}.wf-path strong{display:block}}
"""
