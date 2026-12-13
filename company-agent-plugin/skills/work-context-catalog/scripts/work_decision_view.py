"""Offline decision explorer. IDs belong to a single audited input, never to the whole project."""
import html
import re
from collections import Counter

from work_flowchart import flow_html, flow_markdown
from work_rule_audit import STATES, decision_summary


def e(value):
    return html.escape(str(value))


def _groups(report):
    grouped = {}
    for c in report['checks']:
        if re.fullmatch(r'D[1-9]\d?', c['id']):
            grouped.setdefault(c['id'], []).append(c)
    return grouped


def _state(checks):
    states = {c['state'] for c in checks}
    return 'different' if 'different' in states else 'unknown' if 'unknown' in states else 'match'


def _prefix(report):
    return f"review-{int(report['input'])}"


def _label(report, key):
    ctx = report.get('decision_context', {}).get(key, {})
    return ctx.get('label') or report['title']


def _link(report, key, checks):
    state = _state(checks)
    return (f'{_prefix(report)}-proof-{key}', STATES[state], state)


def connect_versions(data):
    """A unique similar program is a navigation hint, never evidence for the other run."""
    cases = data.get('cases', [])
    for i, case in enumerate(cases, 1):
        shape = case.pop('shape', '')
        if not shape or 'logic_input' in case:
            continue
        matches = [r for r in data['logic'] if r.get('shape') == shape]
        if len(matches) != 1:
            continue
        report = matches[0]
        if 'similar_case' in report:
            cases[report['similar_case'] - 1].pop('similar_input', None)
            report['ambiguous'] = True
            report.pop('similar_case')
            report.pop('similar_nodes', None)
        elif not report.get('ambiguous'):
            case['similar_input'] = report['input']
            report['similar_case'] = i
            report['similar_nodes'] = [d['id'] for d in case['flow']['decisions']
                                       if d['id'] in case.get('source_sites', {})]
    for report in data['logic']:
        report.pop('shape',None)


def case_links(case, reports):
    # A shared number or title is insufficient. Require the same inspected folder and a trace ID.
    links = {}
    for report in reports:
        if report['input'] != case.get('logic_input'):
            continue
        for key, checks in _groups(report).items():
            if report.get('decision_context', {}).get(key, {}).get('trace'):
                links[key] = _link(report, key, checks)
    return links


def case_evidence(case, reports, prefix):
    links = case_links(case, reports)
    related = next((r for r in reports if r['input']==case.get('similar_input')), None)
    for d in case['flow']['decisions']:
        key = d['id']
        if key in links:
            continue
        site = case.get('source_sites',{}).get(key)
        kind = '업무서와 코드' if site else '업무서 기준'
        if site and related and related.get('decision_context',{}).get(key,{}).get('trace') and key in _groups(related):
            kind = '코드와 비교 자료'
        links[key] = (f'{prefix}-text-{key}', kind, 'recorded')
    return links


def case_excerpts(case, reports):
    # The procedure, the recorded program and a distinct workbook may belong to different runs.
    related = next((r for r in reports if r['input']==case.get('similar_input')), None)
    excerpts = {}
    for d in case['flow']['decisions']:
        key = d['id']
        site = case.get('source_sites',{}).get(key)
        items = []
        if site:
            items.append(f'<b>{e(site["source_location"])} / 현재 코드</b><code class="literal">{e(site["source_text"])}</code>')
        if case.get('user_quotes'):
            ref, quote = case['user_quotes'][0]
            items.append(f'<details><summary>원래 업무 요청 {e(ref)}</summary><p>{e(quote)}</p></details>')
        if site and related and related.get('decision_context',{}).get(key,{}).get('trace') and key in _groups(related):
            dest = f'{_prefix(related)}-proof-{key}'
            items.append(f'<a class="other-version" href="#{dest}">별도 자료 / {e(related["title"])} {key} 요청과 코드, 수식 보기 →</a>')
        elif not site:
            items.append('연결할 수 있는 구현 원문이 없습니다.')
        else:
            items.append('이 판단에 연결된 엑셀 수식이 없습니다.')
        excerpts[key] = ''.join(items)
    return excerpts


def session_links(chart, data):
    # Only an unambiguous request line and literal condition can link a general activity diagram.
    links = {}
    for node in chart.get('decisions', []):
        condition = ' '.join(node.get('condition', '').split()).rstrip(' ?？.')
        if len(condition) < 6 or not node.get('id') or not node.get('refs'):
            continue
        matches = []
        for report in data.get('logic', []):
            for key, checks in _groups(report).items():
                ctx = report.get('decision_context', {}).get(key, {})
                session, _, line = ctx.get('record', '').partition(':')
                alias = data.get('history_aliases', {}).get(session)
                if not alias or f'{alias}:{line}' not in node['refs']:
                    continue
                if any(condition in ' '.join(c.get('quote','').split()) for c in checks):
                    matches.append(_link(report, key, checks))
        if len(matches) == 1:
            links[node['id']] = matches[0]
    return links


def _path(label, action, kind, target):
    return dict(label=label, action=action, kind=kind, target=target)


def _route(report, groups):
    """Visualize the scope of the comparison. Only proven control edges can lead back."""
    ctx = report.get('decision_context', {})
    children = {}
    for key in groups:
        parent = ctx.get(key, {}).get('parent')
        if parent in groups:
            children.setdefault(parent, []).append(key)
    columns = {}
    for key in groups:
        columns.update(ctx.get(key, {}).get('columns', {}))
    names = list(dict.fromkeys(v for v in columns.values() if v))
    inputs = ', '.join(names[:6]) + (' 외' if len(names)>6 else '')
    steps = [dict(id='S1', label=inputs or report['title'], status='판단에 쓰는 입력값' if inputs else '대조할 업무')]
    decisions = []
    knowledge = []
    for key, checks in groups.items():
        meta = ctx.get(key, {})
        parent = meta.get('parent')
        label = meta.get('label')
        quote = next((c['quote'] for c in checks if c.get('quote')), '')
        expression = next((c['expect'] for c in checks if c.get('expect')), '')
        title = label or quote or expression or '판단 기준 미확인'
        refs = [meta['record']] if meta.get('record') else []
        paths = []
        if not expression:
            paths.append(_path('미확인', '판단 기준과 연결 위치 검토', 'review', 'HOLD'))
        elif key in children:
            for child in children[key]:
                paths.append(_path('충족', _label(report, child) + ' 확인', 'check', child))
            paths.append(_path('미충족', '후속 판단 생략', 'next', 'END'))
        elif parent in groups and meta.get('retry'):
            hold = meta.get('hold')
            paths.append(_path('충족', '추가 처리 보류' if hold else '반복 종료',
                               'review' if hold else 'next', 'HOLD' if hold else 'END'))
            paths.append(_path('미충족', '회차를 늘리고 다시 판단', 'retry', parent))
            knowledge.append(dict(decision=key, label='반복 경로', basis='Python 분기 구조',
                                  text=f'판단 {parent}의 조건을 만족한 행만 {key}에서 확인합니다. 실제 반복 횟수는 실행 이력이 필요합니다.'))
            if meta.get('hold_quote'):
                knowledge.append(dict(decision=key, label='보류 조건', text=meta['hold_quote'],
                                      refs=refs, basis='이전 대화'))
        else:
            paths.extend([_path('충족', '조건에 해당', 'next', 'END'),
                          _path('미충족', '조건에 해당하지 않음', 'next', 'END')])
        if quote:
            knowledge.append(dict(decision=key, label='사용자 요청' if refs else '대조 문구',
                                  text=quote, refs=refs, basis='이전 대화' if refs else '입력 조건'))
        decisions.append(dict(id=key, after='S1', condition=title, paths=paths,
                              basis='판단 근거 확인' if expression else '추가 확인 필요', refs=refs))
    return dict(audited=True, steps=steps, decisions=decisions, knowledge=knowledge)


def diagram_markdown(report):
    groups = _groups(report)
    if not groups:
        return []
    return flow_markdown(_route(report, groups))


def _check(c):
    state = c['state']
    place = c['place'] + (f" ({c['count']:,}셀)" if c['count'] > 1 else '')
    if c.get('line'):
        place += f" / 업무서 {c['line']}행"
    out = [f'<div class="logic-row logic-{state}"><div class="source-line"><strong>{e(place)}</strong>'
           f'<span class="proof-flag">{STATES[state]}</span></div>']
    if c.get('source_text'):
        legend = 'Python 원문' if c['source']=='Python' else '엑셀 원문'
        if c['count'] > 1:
            legend += ' / 대표 셀 ' + c['source_location'].split('!')[-1]
        out.append(f'<span class="proof-label">{e(legend)}</span><code class="literal">{e(c["source_text"])}</code>')
    elif c['source'] in ('Python','Excel'):
        out.append('<p>원문을 안전하게 표시할 수 없습니다.</p>')
    if c.get('delta'):
        out.append(f'<p class="logic-change">{e(c["delta"])}</p>')
    if c.get('reason'):
        out.append('<p>' + e(c['reason']) + '</p>')
    if c.get('measured'):
        scope = '선행 조건을 충족한 ' if c.get('gate') else ''
        out.append(f'<p>{scope}엑셀 입력 {c["measured"]:,}행 중 <b>{c["impact"]:,}행</b>에서 판정이 달라집니다.</p>')
    if 'expect' in c:
        out.append('<details><summary>비교한 조건식</summary>')
        if c.get('gate'):
            out.append(f'<p>영향 집계 대상</p><code>{e(c["gate"])}</code>')
        if c.get('raw_measured', 0)>c.get('measured', 0):
            out.append(f'<p>선행 조건을 적용하지 않으면 {c["raw_measured"]:,}행 중 {c["raw_impact"]:,}행입니다.</p>')
        out.append(f'<p>요청 조건</p><code>{e(c["expect"])}</code>')
        if c.get('actual'):
            out.append(f'<p>구현 조건</p><code>{e(c["actual"])}</code>')
        out.append('</details>')
    return ''.join(out) + '</div>'


def _panel(report, key, checks, note_links=None):
    target, status, state = _link(report, key, checks)
    ctx = report.get('decision_context', {}).get(key, {})
    out = [f'<div class="proof status-{state}" tabindex="-1" id="{target}">',
           f'<div class="proof-heading"><strong>{key}　{e(_label(report,key))}</strong>'
           f'<a href="#{_prefix(report)}-map-{key}">순서도로 ↑</a></div>']
    if report.get('similar_case') and ctx.get('trace') and key in report.get('similar_nodes', []):
        out.append(f'<a class="other-version" href="#case-{report["similar_case"]}-map-{key}">비슷한 코드가 쓰인 별도 업무 이력 보기 →</a>')
    if related := (note_links or {}).get(target):
        out.append('<div class="map-tags">관련 지식 ' + ''.join(
            f'<a class="map-ref knowledge" href="#{e(dest)}">{e(label)}</a>' for dest, label in related) + '</div>')
    item = checks[0]
    if item.get('quote'):
        origin = item.get('origin', '')
        label = '사용자 요청 원문' if origin.startswith('사용자 기록 R') else '대조한 요청'
        out.append(f'<blockquote class="logic-quote"><b>{label}</b><p>“{e(item["quote"])}”</p>'
                   + (f'<p>“{e(ctx["hold_quote"])}”</p>' if ctx.get('hold_quote') else '') +
                   f'<small>{e(origin)}</small></blockquote>')
    elif item.get('expect'):
        out.append('<p>요청 원문 미확인 / 지정한 조건</p><code>'+e(item['expect'])+'</code>')
    else:
        out.append('<p>이 판단과 연결된 요청 원문을 찾지 못했습니다.</p>')
    fields = {}
    for c in sorted(checks, key=lambda c:(c['source']!='Python', c['state']=='match')):
        out.append(_check(c))
        fields.update(c.get('fields', {}))
    if fields:
        labels = [f'<span><b>{e(col)}</b> {e(ctx.get("columns",{}).get(col,""))} <code>{e(name)}</code></span>'
                  for col,name in sorted(fields.items())]
        out.extend(['<div class="proof-columns"><strong>엑셀 열과 변수</strong>', *labels, '</div>'])
    return ''.join(out) + '</div>'


def _count(checks):
    counts = Counter(c['state'] for c in checks)
    return ' '.join(f'<span class="tally status-{k}">{label} {counts[k]}</span>' for k,label in
                    [('different','불일치'),('unknown','확인 필요'),('match','일치')] if counts[k])


def report_html(reports, *, note_links=None):
    # Review differences before complete matches. Keep the stable input numbers for cross-links.
    ordered = sorted(reports, key=lambda r: _state(r['checks'])=='match')
    out = ['<div id="decision-index"><h3>요청 조건과 구현 대조</h3>',
           f'<p>{decision_summary(reports)}</p><nav aria-label="대조 업무 선택">']
    for report in ordered:
        out.append(f'<a href="#{_prefix(report)}"><strong>{e(report["title"])}</strong>'
                   f'<span>{_count(report["checks"])}</span></a>')
    out.append('</nav><p>마름모가 있는 판단을 누르면 해당 요청과 코드, 엑셀 수식을 볼 수 있습니다. '
               '영향 행 수는 엑셀 입력 기준이며 서로 겹칠 수 있습니다.</p></div>')
    for report in ordered:
        prefix = _prefix(report)
        checks = report['checks']
        groups = _groups(report)
        info = report.get('structure', {})
        out.append(f'<article class="logic-audit" id="{prefix}"><div class="audit-heading">'
                   f'<h4>{e(report["title"])}</h4><span>{_count(checks)}</span>'
                   '<a href="#decision-index">업무 목록 ↑</a></div>')
        if info.get('definitions_only'):
            out.append('<p>함수 정의에서 조건을 확인했습니다. 실제 호출 여부는 확인되지 않았습니다.</p>')
        notes = report.get('provenance', [])
        if notes:
            out.append(f'<p class="file-hint">{e(notes[0])}</p>')
        if groups:
            links = {k:_link(report, k, items) for k, items in groups.items()}
            by_priority = sorted(groups, key=lambda k:_state(groups[k])=='match')
            panels = '<div class="proof-stack">' + ''.join(_panel(report, k, groups[k], note_links) for k in by_priority) + '</div>'
            out.append(flow_html(_route(report, groups), prefix, evidence=links, panels=panels))
        for c in checks:
            if c['id'] not in groups:
                out.append(_check(c))
        if notes[1:] or info:
            out.append('<details class="review-guide"><summary>파일 버전과 요청 변경 이력</summary>')
            if info:
                out.append(f'<p>Python 구조　분기 {info["branches"]}개, 반복 {info["loops"]}개, 함수 {info["functions"]}개</p>')
                if info['operations']:
                    out.append('<p>코드에서 확인한 동작　' + e(', '.join(info['operations'])) + '</p>')
            out.extend(f'<p>{e(note)}</p>' for note in notes[1:])
            out.append('</details>')
        out.append('</article>')
    return ''.join(out)


REVIEW_CSS = r"""
/* Fragment navigation keeps the local HTML usable with scripting blocked. */
:root{--ink:#1b263d;--muted:#52627b;--line:#dae1ed;--accent:#4945ad;--canvas:#f4f6fb}
body{line-height:1.66;letter-spacing:-.018em}
main{max-width:1340px;padding:34px clamp(14px,3vw,42px) 60px}
.hero .brand-mark{border-radius:9px;background:#423d9b;box-shadow:none}
.hero .eyebrow{font-size:12px;letter-spacing:.06em;color:#484093}
.hero h1{margin:12px 0 4px;font-size:clamp(27px,3vw,36px)}
.hero .lead{margin:6px 0;font-size:16px}
.card{border-radius:16px}.report-section>h2:before{background:#6861c3}
.account-map .section-lead,.account-map small,.quick-link,.download,.overview-counts{font-size:14px}
.account-map .wf-grid small{color:#4f607a;font-size:13px}
.account-map .wf-chart strong,.account-map .wf-guide ol>li strong{font-size:16px}
.account-map .wf-chart,.account-map .wf-guide li p{font-size:15px}
.account-map .wf-guide small{font-size:13px}
.account-map .wf-knowledge>div{font-size:14px}
.account-map .wf-guide .wf-inspect{display:inline-block;color:#4941ab;font-weight:600;padding:4px 0;text-decoration:underline}
html:has(.map-jumps){scroll-padding-top:60px;scroll-behavior:auto}
.map-jumps{position:sticky;top:0;z-index:6;display:flex;align-items:center;gap:4px;margin:0 -4px 14px;border-bottom:1px solid var(--line);background:#fff;padding:4px 0}
.map-jumps a{padding:8px 10px;line-height:1.55;font-size:15px;font-weight:600;color:#494391;text-decoration:none;border-radius:6px}
.map-jumps a:hover,.map-jumps a:focus-visible{color:#272070;background:#efedff;text-decoration:underline}
.map-jumps a b{display:none}
.map-jumps a:last-child{margin-left:auto}
.map-picker,.note-help{padding:6px 0;margin:0 0 14px;border:0;color:var(--accent)}
.map-picker nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,272px),1fr));gap:4px 8px;margin:10px 0}
.map-picker a{display:flex;gap:10px;align-items:baseline;padding:7px 12px;border-radius:5px;font-size:14px;text-decoration:none;color:var(--ink);background:#f5f7fb}
.map-picker a b{color:var(--accent);font-size:13px;font-weight:600}
.map-picker>strong{display:block;font-size:14px;color:var(--muted);margin:12px 0 4px}
.map-picker a:hover,.map-picker a:focus-visible{background:#efedff;text-decoration:underline}
.note-topics a{font-size:14px;padding:7px 11px}
.note-topics b{font-size:13px;color:#4d5281;margin-left:4px}
.note-group{display:flex;align-items:baseline;gap:8px;margin:20px 0 9px;font-size:18px}
.note-group small{white-space:nowrap}
.note-group:target{color:var(--accent)}
.note-heading{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:14px;color:#4a5a72}
.map-notes li{min-width:0}.map-notes li:only-child{grid-column:1/-1}
.map-notes p{font-size:16px;font-weight:500;line-height:1.65}
.map-notes small{font-size:14px}.map-notes .note-context{color:#364463;margin-bottom:4px}
.map-notes .note-source{display:inline-block;font-size:14px;font-weight:600;padding:6px 0}
.map-back{border-top:1px solid var(--line);padding-top:8px;color:var(--muted)}
.map-back a{font-size:14px}
@media(max-width:920px){.map-jumps{gap:0;justify-content:space-between}.map-jumps a{padding:11px clamp(2px,.8vw,10px);font-size:14px}.map-jumps a:last-child{margin-left:0}.map-jumps a span{display:none}.map-jumps a b{display:block;font-weight:600}}
@media(max-width:340px){.map-jumps a{font-size:13px;padding-inline:1px}}
#decision-index{scroll-margin:32px}
#decision-index h3{font-size:19px;display:inline-block;margin:0 14px 8px 0}
#decision-index h3+p{display:inline-block;color:#465678;margin:0}
#decision-index nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(218px,100%),1fr));gap:12px;margin:12px 0}
#decision-index nav a{padding:15px 17px;border:1px solid #d8dfed;background:#fafbff;border-radius:12px;display:grid;gap:12px;text-decoration:none;color:var(--ink)}
#decision-index nav a:hover,#decision-index nav a:focus-visible{border-color:#6156c8;background:#f2f1ff}
#decision-index nav a strong{font-size:17px}
#decision-index nav a strong:after{content:'↓';float:right;color:#5553aa}
#decision-index p:last-child,.file-hint{color:#53617c;font-size:14px;line-height:1.6}
.status-different,.logic-different{--ink-state:#9f2442;--state-bg:#ffedf0;--edge:#c04761}
.status-match,.logic-match{--ink-state:#10624f;--state-bg:#e4f6ef;--edge:#25806a}
.status-unknown,.logic-unknown{--ink-state:#85460c;--state-bg:#fff1dc;--edge:#a86820}
.tally,.proof-flag,.wf-select .wf-open span{display:inline-block;font-size:13px;font-weight:700;background:var(--state-bg);color:var(--ink-state);padding:3px 9px;border-radius:6px;white-space:nowrap;line-height:1.55}
.logic-audit{border-top:1px solid var(--line);margin:26px 0 0;padding:24px 0 0;scroll-margin-top:28px}
.audit-heading,.proof-heading,.source-line{display:flex;gap:8px 12px;justify-content:space-between;align-items:center;flex-wrap:wrap}
.audit-heading{justify-content:start}
.audit-heading h4{font-size:23px;margin:0}
.audit-heading a,.proof-heading a{margin-left:auto;font-size:14px;font-weight:600;text-underline-offset:4px}
.file-hint{margin:6px 0}
.review-pair{grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:clamp(18px,2vw,32px);margin:20px 0}
.wf-select{cursor:pointer;background:#f6f6ff}
.wf-select .wf-open{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:5px}
.wf-select .wf-open:after{content:"";position:absolute;inset:0;border-radius:9px}
.wf-select .wf-open:focus-visible:after,.wf-select .wf-open:hover:after{outline:3px solid #7972cb;outline-offset:1px}
.wf-select:focus-within{border-color:#534db2}
.wf-select .wf-open strong{flex:1 1 9em}
.wf-select .wf-open span{margin-left:auto;border:1px solid var(--edge)}
.review-pair .wf-chart figcaption{font-size:17px}
.review-pair .wf-chart figcaption:after{content:"판단을 눌러 근거 보기";font-size:13px;color:#59578b;float:right;font-weight:500}
.review-pair .wf-grid{row-gap:18px}
.status-recorded{--ink-state:#433d97;--state-bg:#f1efff;--edge:#8984bc}
.case-excerpt{background:#f6f8fd;padding:10px 12px;border-radius:6px;margin:8px 0;font-size:14px;color:#344569}
.case-excerpt .literal{display:block;font:14px/1.6 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0}
.wf-pair a.other-version{display:inline-block;text-decoration:underline;color:#4945a3;font-weight:600;font-size:14px;padding:5px 0}
.proof-stack{min-width:0}
.proof{padding:18px;border:1px solid var(--line);border-radius:14px;background:#f8faff;color:var(--ink);scroll-margin-block-start:40px}
.proof+.proof{margin-top:14px}
.proof .proof-heading{font-size:18px}
.proof .proof-heading a{color:#4945a3}
.wf-pair .proof:target{border-radius:14px;background:#f8faff;outline:2px solid #7972cb;outline-offset:0}
.proof blockquote.logic-quote{border:0;border-left:3px solid #6b62c7;background:#eeeffd;color:#242e55;border-radius:0 8px 8px 0;margin:14px 0;padding:12px 16px}
.proof .logic-quote b,.proof .logic-quote small{font-size:13px;color:#494682}
.proof .logic-quote p{margin:4px 0;font-size:16px;line-height:1.65;font-weight:500}
.proof code{font:14px/1.6 Consolas,'Malgun Gothic',monospace;white-space:pre-wrap;overflow-wrap:anywhere;letter-spacing:0;word-break:break-word}
.proof .logic-row{display:block;padding:14px;background:white;color:#253655;border:1px solid var(--line);border-left:4px solid var(--edge);border-radius:8px;margin:10px 0}
.proof .logic-row .source-line{font-size:15px}
.proof .logic-row summary{font-size:14px;font-weight:600;color:var(--accent);padding-top:5px}
.proof .logic-row p{color:#45536c;font-size:14px}
.proof .logic-row b,.proof .logic-row .logic-change{color:var(--ink-state);font-weight:700}
.proof .logic-row .logic-change{font-size:15px}
.proof .proof-label{display:block;color:#51607a;font-size:13px;margin:8px 0 4px}
.proof code.literal{display:block;padding:7px 10px;background:#eef3f9;border-radius:6px;color:#192f54}
.proof-columns{display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;font-size:13px;color:#455570;margin:12px 0 0}
.proof-columns span{display:inline-block}
.proof-columns b{color:#374399}
.proof-columns code{font-size:13px}
.review-guide{border-top:1px solid var(--line);margin:0;padding:0 4px}
.review-guide summary{color:#423e95;font-weight:600;font-size:15px;cursor:pointer;padding:10px 0}
.review-guide p{font-size:14px}
.review-guide .wf-guide{border:0;padding:4px 0 16px}
@supports selector(:has(*)){
 @media screen{
   .proof-stack .proof:not(:first-child):not(:target),.proof-stack:has(.proof:target)>.proof:first-child:not(:target){display:none}
   .proof-stack .proof:target{margin:0}
 }
}
@media(max-width:940px){.review-pair{grid-template-columns:minmax(0,1fr)}.proof{padding:12px}.proof-stack{width:100%}}
@media(max-width:640px){main{padding:18px 10px 32px}.account-map.card{padding:16px 12px}.audit-heading h4{font-size:20px;width:100%}
#decision-index nav{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
#decision-index nav a{padding:10px 8px;gap:7px}#decision-index nav a strong{font-size:15px}
.tally{font-size:12px;padding:2px 5px}
.proof .logic-row{padding:10px}.proof .logic-quote p{font-size:15px}.proof .logic-quote small{font-size:12px}
.wf-path{padding:9px 6px}.wf-chart .wf-path strong{font-size:13px}.proof .proof-heading{font-size:16px}
.review-pair .wf-select .wf-open strong{flex-basis:100%}.wf-select .wf-open span{margin-left:0}}
@media print{.proof-stack .proof{display:block!important;break-inside:avoid}.review-pair .wf-select .wf-open:after{content:none}.proof-heading a,.audit-heading a,.map-jumps,.map-picker,.note-help,.note-topics{display:none}.map-notes{display:block}.map-notes>li{margin:6px 0}.note-group{break-after:avoid}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""
