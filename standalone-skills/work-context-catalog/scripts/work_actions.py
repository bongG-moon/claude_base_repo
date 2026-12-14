"""Business labels from user intent and bounded, observable call features.

No raw arguments, command lines, result values or skill bodies are retained.
"""
from heapq import nsmallest
import json
import re

from work_candidates import _BLOCK
from work_process import request_steps, _visible_request

_SLASH = re.compile(r'^/([\w-]{1,64})(?=\s|$)')
_COMMAND = re.compile(r'<command-name>\s*/?([\w-]{1,64})\s*</command-name>')
_ARGS = re.compile(r'<command-args>(.*?)</command-args>', re.S)
_DEFAULT = dict(read='읽기', dedupe='중복 제거', clean='정리', filter='선별', aggregate='집계',
                join='연결', analyze='분석', visualize='시각화', write='작성', verify='검증',
                fix='수정', publish='저장')
_VERBS = set('추출 수집 조회 검색 요약 검토 진단 측정 조사 계산 합산 산출 변환 정제 정렬 분류 전처리 제외 매칭 조인 병합 결합 비교 대조 테스트 점검 검사 확인 편집 구현 개선 게시 배포 전송 발송 공유 갱신 판정'.split())
_GENERAL = {'', '앞선 자료', '자료', '파일', '데이터', '결과', '내용', '그대로', '이번', '위 결과', '그 결과', '작업'}
_OUTPUT = re.compile('보고서|리포트|발표자료|대시보드|요약본|슬라이드|제안서|기획서|PPT|HTML|CSV|엑셀', re.I)
_FILE = re.compile(r'(?i)(?<![^\s,;])(?:[^\s,;]*[/\\][^\s,;]*|[^\s,;]+\.(?:xlsx?|csv|json|py|md|html|pdf|pptx?)(?:[을를와과의도만]|에서)?(?=\s|[,.]|$))')
_CONTROL = re.compile(r'(?:스킬이|스킬로|스킬의|프로젝트 안에서만|\.claude|work-context-catalog|'
                      r'^(?:(?:결과|현재|기본|해당|별도|중간|작업|새) )?(?:폴더|경로|디렉토리|파일명|파일만|스킬|도구|명령|스크립트|설명서|시트)$)', re.I)
_NAMED_JOB = re.compile(r'^(?:(?:이번|다음|가상|기존)\s+)?((?:[가-힣A-Za-z]{2,10}\s+){1,5})업무를?\s*(?:수행|진행|처리)해')
_GREETING = re.compile(r'^(?:안녕하세요|고마워요?|감사합니다|수고했어(?:요)?|수고하셨습니다)(?:[,.!~\s]+|$)')
_RETRY = r'(?:다시(?:\s*한\s*번)?|한\s*번(?:만)?)'
# Match the entire object of a progress or setup check. A named order, a
# machine status or an access permission is a business subject in its own right.
_CHECK = re.compile(
    r'(?:(?:지금|현재|방금|먼저)\s*)?'
    r'(?:(?:작업\s*)?(?:상태|진행\s*(?:상황|상태|현황|중인지)|진척도)|'
    r'(?:(?:프로젝트|작업|현재)\s*)?(?:폴더|디렉토리|파일\s*목록|작업\s*경로)(?:\s*목록)?|'
    r'(?:파이썬|python|node(?:\.js)?|npm|pip|claude\s*code)\s*(?:버전|설치\s*여부)|'
    r'(?:사용\s*가능한\s*)?(?:스킬|도구|MCP|플러그인)(?:이|가|의|을|를)?\s*'
    r'(?:(?:설치|준비|연결|사용\s*가능)\s*(?:상태|여부|됐는지|되었는지|한지)?|사용할\s*수\s*있는지)?|'
    r'(?:그|위|방금|이전)\s*결과)?(?:을|를|은|는|만)?\s*'
    rf'(?:좀\s*)?(?:{_RETRY}\s*)?(?:더\s*)?(?:확인|체크|알려)'
    r'(?:만)?(?:해|하)?\s*(?:줘|주세요|주고|고|부탁해)?', re.I)
_EXPLAIN_ONLY = re.compile(
    r'(?:(?:방법|사용법|하는\s*법)(?:을|만)?\s*(?:설명|알려)|설명만\s*해|'
    r'(?:가능한지|할\s*수\s*있는지)\s*(?:만\s*)?(?:설명|알려))'
    r'(?:해)?\s*(?:줘|주세요|주고|부탁해)?$')
_DECLINED = re.compile(
    r'(?:지(?:도|는)?\s*(?:마(?:세요)?|말(?:고|아(?:\s*(?:줘|주세요))?)?)|'
    r'안\s*해도\s*(?:돼(?:요)?|되(?:고|요|며|는데)|됩니다)|'
    r'할\s*필요(?:가|는)?\s*없(?:어(?:요)?|고|습니다))$')
_BOUNDARY = re.compile(r'(?<=하고)\s+|(?<=하되)\s+|(?<=주고)\s+|(?<=한 뒤)\s+|(?<=한 후)\s+|'
                       r'(?<=한 다음)\s+|(?<=말고)\s+|(?<=없고)\s+|(?<=되고)\s+|,\s+')


def _support_only(segment):
    segment = ' '.join(segment.split()).rstrip(' .!?。~')
    return (not segment or _CHECK.fullmatch(segment) or _EXPLAIN_ONLY.search(segment)
            or _DECLINED.search(segment) or re.fullmatch(r'(?:짧게|간단히|간략히)\s*요약해\s*(?:줘|주세요)', segment))


def _catalog_assignment(text):
    """Summarize explicit audit requests without treating installation or file names as work."""
    tasks = []
    if re.search(r'이전|과거|사용 기록|사용 내역|대화', text) and re.search(r'찾|분석|정리|추출', text):
        tasks.append('이전 업무 기록 분석')
    if re.search(r'대조|검증|비교|점검|일치하는지', text):
        if re.search(r'가정.{0,18}(?:바꿔|테스트|하면)', text):
            tasks.append('가정 변경에 따른 판정 차이 분석')
        elif re.search(r'구현|파이썬|Python|코드|공식|수식|엑셀|기준|조건|사용자 기록', text, re.I):
            tasks.append('요청 대비 실제 조건 대조')
    if re.search(r'처리 (?:경로|이력).{0,12}(?:검증|대조)', text):
        tasks.append('분기별 처리 이력 검증')
    if re.search('순서도|흐름도', text):
        tasks.append('업무 절차 시각화')
    if re.search(r'지식.{0,10}(?:후보|정리|추출)', text):
        tasks.append('업무 지식 후보 추출')
    return '. '.join(tasks)


def invocation(text):
    """Claude stores slash requests as plain text or tagged command envelopes."""
    text = text.strip()
    match = _COMMAND.search(text[:512]) if text.startswith('<command-') else None
    if match:
        args = _ARGS.search(text)
        return match[1], args[1].strip() if args else ''
    match = _SLASH.match(text)
    return (match[1], text[match.end():].strip()) if match else ('', text)


def business_intent(text, skill='', *, context=None):
    """Leave delivery preferences and negated checks out of the task parser."""
    # Keep embedded code out of both the task classifier and the target parser.
    text = _visible_request(re.sub(r'```[\s\S]*?```', ' ', text[:32000]))
    if re.search(r'(?:확인했다|알겠다고|기억했다).{0,12}(?:한 줄|답해|답변)', text) and re.search(r'아직|지금은', text):
        return ''
    catalog = skill == 'work-context-catalog' or 'work-context-catalog' in text
    text = re.sub(r'^\d{1,2}주차\s+', '주간 ', text)
    text = re.sub(r'(?<!\w)미확인(?!\w)', '미정', text)
    clauses = re.split(r'(?<=[.!?。])\s+|[\n;]+', text)
    cleaned = []
    skipped = False
    for clause in clauses:
        if not clause.strip():
            continue
        clause = _GREETING.sub('', clause.strip())
        # Filter only the affected part of a compound instruction. Retain the
        # original punctuation and connectors when nothing was excluded.
        parts = _BOUNDARY.split(clause)
        remaining = [part for part in parts if not _support_only(part)]
        if len(remaining) != len(parts):
            skipped = True
            if not remaining:
                continue
            clause = ' '.join(remaining)
        if re.match(r'^(?:스킬이 (?:작성|생성|계산)|(?:최종 )?(?:답변|응답)은|(?:해당|지정한) 폴더에만|'
                    r'(?:이 |현재 )?프로젝트 안에서만|(?:이 |현재 )?프로젝트의 기록만)', clause):
            continue
        if re.match(r'^(?:원본은?\s+.*\.(?:xlsx?|csv|md|pptx?|html)|디자인과? (?:분량|나머지)|'
                    r'(?:기본|결과는?|결과만)\s+(?:결과\s+)?(?:파일|폴더|경로|outputs|기본\s+경로)|새 파일\s+\S+[/\\]|'
                    r'(?:가상|예시)\s+.*\d+\s*(?:건|개|명|행|주차)|\d+장\s+분량|'
                    r'(?:파일|원본)(?:은|을)?\s*(?:변경|수정)하지\s*(?:말|마)|'
                    r'브라우저\s*(?:검사|확인).{0,12}(?:생략|제외)|(?:저장\s*)?(?:경로|파일명)은)', clause.strip(), re.I):
            continue
        # Decisions quoted from minutes belong to the team, not to Claude.
        if skill == 'meeting-actions' and not re.search(r'정리해|정리하|작성해|분류해|뽑아|추출해|만들어', clause):
            continue
        if re.search(r'(?:^|\s)(?:앞으로|항상|다음부터)\s+', clause) and re.search(r'부터\s*(?:작성|보여|써)', clause):
            continue
        cleaned.append(re.sub(r'브라우저\s*(?:검사|확인).{0,10}(?:생략|제외)\w*', '', clause))
    text = ' '.join(cleaned)
    if skipped and not text and context is not None:
        context['assignment'] = 'support'
    if catalog and not re.search(r'설명만|방법만|가능한지|금지|필요\s*없|안\s*해도', text):
        assignment = _catalog_assignment(text)
        if assignment:
            if context is not None:
                context['assignment'] = 'catalog'
            return assignment
    return _FILE.sub(' ', text)


def requested_actions(skill, text, summary, verbs, *, context=None):
    """Distil the assignment, not the supporting facts attached to a slash request."""
    found = labels(summary, verbs)
    if '판정' in verbs:
        # Keep the outcome, not quantities, implementation details or a quoted threshold.
        matched = re.search(r'(?:이면|라면|하면|일 때)\s+((?:[가-힣]{2,8}\s+){0,2}[가-힣]{2,8}?)'
                            r'(?:으로|로)\s*판정(?:해|하)', text)
        if matched and not _BLOCK.search(matched[1]):
            return [matched[1] + ' 판정'] + [k for k in found if k.endswith('보고서 작성')]
    job = _NAMED_JOB.match(text)
    if job and summary['kind'] == 'work' and not _BLOCK.search(job[1]):
        # A named assignment often lists its operations with commas and omits the object.
        if context is not None:
            context['assignment'] = 'named'
        name = job[1].strip()
        subject = re.sub(r' (?:검증|분석|작성|집계|점검)$', '', name)
        steps = [name]
        for token in verbs:
            if token in ('조회','전처리','정제','결합','병합','집계','산출','계산','분류'):
                steps.append(subject + ' ' + token)
        if any(w.endswith('보고서 작성') for w in found):
            steps.append(subject + ' 보고서 작성')
        return list(dict.fromkeys(steps))
    if not skill or not text:
        return found
    if skill == 'meeting-actions' and re.search('회의|후속|결정', text) and found:
        return [_subject(text, '회의') + '회의 후속 업무 정리']
    if skill == 'report-planner' and '기획' in text and re.search('작성|만들|구성', text):
        return [s for s in found if s.endswith((' 검토', ' 비교', ' 분석'))][:2] + ['보고서 기획안 작성']
    if skill in ('report-audit', 'report-refresh'):
        if re.search(r'하지\s*(?:마|말)|설명만|방법만', text):
            return found
        if skill == 'report-refresh' and re.search('갱신|업데이트|교체', text):
            return [_subject(text, '보고서') + '보고서 갱신']
        if skill == 'report-audit' and re.search('검증|대조|점검|검사', text):
            return [_subject(text, '보고서') + '보고서 수치 검증']
    return found


def _subject(text, noun):
    # No filenames, identifiers, quoted evidence or arbitrary paths from the request.
    match = re.match(r'^(?:기존\s+)?((?:[가-힣]{2,10}\s+){1,4})' + noun, text)
    return match[1] if match and not _BLOCK.search(match[1]) else ''


def labels(summary, verbs):
    found = []
    subject = ''
    for step, token in zip(summary['steps'], verbs):
        target = re.sub(r'^(?:(?:하고|하고서|해서|하여|해주고|해|한|그러고|이를|기준으로|뒤|다음|그다음|결과를|다시|바탕으로|및)\s+)+', '', step['target'])
        target = re.sub(r'^(?:(?:위 |그 |이 )?(?:결과|자료|내용) (?:이용해 |활용해 |기반 |가지고 )?|'
                        r'어제 |오늘 |그제 |이번 |지난 |방금 |이걸 |지금 )+', '', target)
        target = re.sub(r'(?i)(?:\S+\.(?:xlsx?|csv|json|py|md|html|pdf|pptx?)\b|\b[\w-]*\d{5,}[\w-]*\b)', '', target).strip()
        target = ' '.join(target.removesuffix(' 중복 항목').split())
        target = re.sub(rf'(?:^| ){_RETRY}$', '', target)
        if target in _GENERAL:
            target = subject
        elif target.endswith('별') and subject and len(target.split()) == 1:
            target += ' ' + re.sub(r'^\S+별\s+', '', subject)
        if not target or '가림' in target or _CONTROL.search(target):
            continue
        if re.search(r'(?:^|\s)(?:outputs?|folder|helper|script|path|directory|기본 파일|경로)(?:\s|$)', target, re.I):
            continue
        if not subject:
            subject = target
        verb = token if token in _VERBS else _DEFAULT[step['action']]
        if token.startswith('내보내'):
            verb = '내보내기'
        if verb == '정리' and re.search(r'보고서|리포트|발표자료', target):
            verb = '작성'
        label = target[:48] + ' ' + verb
        if label not in found:
            found.append(label)
    return found


def argument_labels(text, clean):
    # Structured values, paths, quoted data and arbitrary identifiers are not tasks.
    if (not isinstance(text, str) or len(text) > 300 or _BLOCK.search(text)
            or re.search(r'[:=/\\]|--|\b(?:select|from|insert|update|delete)\b|\d{4,}|[\w-]{25,}', text, re.I)):
        return []
    verbs = []
    summary = request_steps(business_intent(text), clean, verbs=verbs)
    return labels(summary, verbs)


# Only recognized operations produce labels. A plain Read/Bash/Skill is never a job.
_CODE_LABELS = {'중복 행을 제거': '중복 행 제거', '빈 값을 보완': '누락값 보완',
    '같은 기준의 행을 묶': '기준별 데이터 분류', '값을 집계': '그룹별 집계', '합계를 계산': '합계 계산',
    '평균을 계산': '평균 계산', '표를 연결': '표 병합', '표를 이어 붙': '표 결합',
    '요약표를 구성': '분류별 요약표 작성', 'CSV 결과를 저장': 'CSV 저장',
    'Excel 결과를 저장': 'Excel 저장', 'HTML 표를 작성': 'HTML 표 작성',
    '조건에 맞는 행을 선택': '조건에 맞는 행 선별', '자동 테스트를 실행': '자동 테스트'}
_SCRIPT = {'query.py': {'execute': '데이터 조회', 'run': '데이터 조회', 'export-csv': 'CSV 내보내기',
                        'workflow': '조회 결과로 후속 데이터 조회'},
           'slides.py': {'build': '발표자료 작성'}, 'regenerate.py': {'build': 'HTML 보고서 작성'},
           'report.py': {'build': 'HTML 보고서 작성'}}
_MCP = {'query_dataset': '등록 데이터 조회', 'search_metadata': '데이터 항목 검색',
        'read_result': '저장 결과 조회', 'export_csv': 'CSV 내보내기'}


# These labels identify how a tool worked, without identifying an assignment.
_TOOL_STEPS = (set(_CODE_LABELS.values()) | set(_MCP.values())
               | {label for runner in _SCRIPT.values() for label in runner.values()}
               | {'갱신 위치 확인', '수식 계산', '기여도 합계 대조', '변경 문구 대조', '지표별 원본 대조',
                  '담당자와 기한을 포함한 조치표 작성', '회의 결정과 제안 구분', '장별 근거와 시각 자료 구성'})
_FORMAT = re.compile(r'(?:(?:통합|결과|최종|새|출력|문서|파일|보고서|발표자료|엑셀|HTML|MD|CSV|PDF|PPTX?|XLSX?) )+'
                     r'(?:작성|저장|내보내기|수정)$', re.I)
_PREP = re.compile(r'(.+) (?:읽기|조회|전처리|정제|정렬|결합|병합|연결)$')
_INPUT_FILE = re.compile(r'(.+?) (?:CSV|엑셀|XLSX?|파일) (?:읽기|전처리|중복 제거|정제|정렬)$', re.I)
_OUTCOME = re.compile(r'(.+?)(?: 보고서)? (?:분석|판정|검증|점검|검토|비교|집계|계산|산출|작성|갱신)$')


def is_tool_step(label):
    """Recognize implementation and format labels when only tool evidence is available."""
    return label in _TOOL_STEPS or bool(_FORMAT.fullmatch(label))


def focus_labels(sources, requested, *, assignment='', sheet_title='', catalog_call=False):
    """Select before pooling requests so a support step cannot inflate an independent task."""
    if assignment == 'catalog':
        return set()
    recorded = {label for label, (basis, _, _) in sources.items() if basis != 'skill'}
    if sheet_title in recorded:
        return {sheet_title}
    direct = [label for label in requested if label in recorded]
    if assignment == 'named' and direct:
        return {direct[0]}
    if not direct:
        if catalog_call:
            return set()
        # A specific skill argument or observed operation can be the only evidence.
        # Unnamed query, file and code operations stay in the detailed history.
        return {label for label in recorded if not is_tool_step(label)}
    # Keep unrelated subjects and stand-alone requests, including a single lookup.
    outcomes = {m[1] for label in direct if (m := _OUTCOME.fullmatch(label))}
    has_outcome = any(_OUTCOME.fullmatch(label) and not _FORMAT.fullmatch(label) for label in direct)
    concrete = {label for label in direct if not _FORMAT.fullmatch(label)
                and not (has_outcome and _INPUT_FILE.fullmatch(label))
                and not ((step := _PREP.fullmatch(label)) and step[1] in outcomes)}
    return concrete or set(direct)


def call_labels(event, payload, clean):
    tool = event['tool'].lower()
    args = payload if isinstance(payload, dict) else {}
    if tool == 'skill':
        return argument_labels(args.get('args'), clean)
    if tool.startswith('mcp__') and tool.split('__')[-1] in _MCP:
        return [_MCP[tool.split('__')[-1]]]
    purpose = event.get('purpose') or {}
    if purpose.get('basis') == 'code_structure':
        return [v for k, v in _CODE_LABELS.items() if k in purpose['text']]
    if tool in ('write', 'write_file', 'edit', 'multiedit'):
        if '/.work/' in str(args.get('file_path') or args.get('path')).replace('\\', '/'):
            return []
        target = event['target']
        if target in ('회의후속업무.md', '보고기획안.md'):
            # Only recognise structure in the proposed file. No body or table values are kept.
            labels = [{'회의후속업무.md': '회의 후속 업무 정리', '보고기획안.md': '보고서 기획안 작성'}[target]]
            content = args.get('content')
            if isinstance(content, str) and len(content) <= 65536:
                headers = [line for line in content.splitlines() if line.startswith('|') and len(line) <= 180]
                if target == '회의후속업무.md':
                    if any('담당' in h and '기한' in h and '상태' in h for h in headers):
                        labels.append('담당자와 기한을 포함한 조치표 작성')
                    if re.search(r'(?m)^\|\s*결정\s*\|', content) and re.search(r'(?m)^\|\s*제안\s*\|', content):
                        labels.append('회의 결정과 제안 구분')
                elif any('근거' in h and ('시각' in h or '표현' in h) for h in headers):
                    labels.append('장별 근거와 시각 자료 구성')
            return labels
        ext = event['target'].lower().rsplit('.', 1)[-1]
        kind = {'pptx': '발표자료', 'xlsx': '엑셀 파일', 'csv': 'CSV', 'html': 'HTML 문서'}.get(ext)
        if kind:
            return [kind + (' 수정' if 'edit' in tool else ' 작성')]
    script = event['target'].lower()
    if event['operation'] == 'Python 코드 실행':
        cmd = args.get('command') or args.get('cmd')
        if isinstance(cmd, str) and not re.search(r'--help\b|(?:^|\s)-h\b', cmd):
            # Name an operation only for its own installed runner, never from its description alone.
            path = cmd[:4096].replace('\\', '/').lower()
            if script == 'work_catalog.py' and '/work-context-catalog/scripts/work_catalog.py' in path:
                if '--probe' in path or ('--past' in path and '--from-chat' not in path):
                    return ['이전 업무 기록 분석'] if '--past' in path else []
                if '--from-chat' in path:
                    return ['요청 대비 실제 조건 대조']
            for slug, runner, label in (
                ('excel-to-pipeline','excel_pipeline.py','엑셀 구조 분석'),
                ('variance-analysis','variance.py','실적 변동 기여도 분석'),
                ('report-audit','audit.py','보고서 수치 검증'),
                ('report-refresh','refresh.py','보고서 갱신' if '--changes' in path else '갱신 위치 확인'),
                ('huashu-presentation','build_index.py','발표자료 작성')):
                if script == runner and f'/{slug}/scripts/{runner}' in path:
                    return [label]
    if script in _SCRIPT and event['operation'] == 'Python 코드 실행':
        cmd = args.get('command') or args.get('cmd')
        if isinstance(cmd, str):
            match = re.search(re.escape(script) + r"""["']?\s+([a-z-]+)(?:\s|$)""", cmd[:2048], re.I)
            if match and match[1] in _SCRIPT[script]:
                action = _SCRIPT[script][match[1]]
                if action == '데이터 조회' and purpose.get('basis') == 'invocation_description':
                    # Name this query only from its own description. A nearby
                    # Skill call alone cannot identify a later unnamed query.
                    described = argument_labels(purpose['text'], clean)
                    if len(described) == 1 and described[0].endswith(' 조회'):
                        return described
                return [action]
    if purpose.get('basis') == 'invocation_description' and tool in ('bash', 'powershell', 'exec_command'):
        if re.search(r'\b(?:ls|mkdir|grep|head|echo|--help)\b|--help\b', str(args.get('command',''))[:2048]):
            return []
        # Do not publish arbitrary English command narratives as task titles.
        if not re.search('[가-힣]', purpose['text']):
            return []
        return argument_labels(purpose['text'], clean)[:3]
    return []


def receipt_actions(script, content):
    """Only a known runner's own small structured response can support extra observations."""
    if (script not in ('excel_pipeline.py', 'variance.py', 'audit.py', 'refresh.py')
            or not isinstance(content, str) or len(content) > 16384 or not content.lstrip().startswith('{')):
        return []
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, dict):
        return []
    if script == 'excel_pipeline.py':
        status = data.get('formula_status')
        if isinstance(status, dict) and type(status.get('computed')) is int and status['computed'] > 0:
            return ['수식 계산']
    if data.get('complete') is True and data.get('status') == 'success':
        if script == 'variance.py' and data.get('verified') is True and 'contribution_total' in data:
            return ['기여도 합계 대조']
        if script == 'refresh.py' and data.get('textVerified') is True:
            return ['변경 문구 대조']
        if script == 'audit.py' and isinstance(data.get('counts'), dict) and data.get('metrics'):
            return ['지표별 원본 대조']
    return []


def title_for(actions, fallback):
    # A task's deliverable and subject distinguish two uses of the same skill.
    words = [a for a, (basis, _, _) in actions.items() if basis != 'skill']
    if not words:
        return (next(iter(actions)) + ' 관련 업무 (추정)') if actions else fallback
    requested = [a for a in words if actions[a][0] == 'request']
    if '가정 변경 따른 판정 차이 분석' in words:
        return '가정 변경에 따른 판정 차이 분석'
    if '요청 대비 실제 조건 대조' in words:
        return '업무 절차 정리 및 요청 조건 대조' if '업무 절차 시각화' in words else '요청 조건과 구현 대조'
    if requested and '엑셀 구조 분석' in words and not any(_OUTPUT.search(k) and k.endswith(' 작성') for k in words):
        words = requested
    for word in words:
        if word.endswith(('보고서 갱신', '보고서 수치 검증', '회의 후속 업무 정리', '기여도 분석')):
            return word
    deliverable = next((w for w in reversed(words) if _OUTPUT.search(w) and w.endswith((' 작성', ' 제작', ' 수정'))), '')
    first = (requested or words)[0].rsplit(' ', 1)[0]
    if deliverable and _FORMAT.fullmatch(deliverable) and requested:
        source = _INPUT_FILE.fullmatch(requested[0])
        if source:
            first = source[1]
    if deliverable and first not in deliverable and not _OUTPUT.search(first):
        return (first + ' ' + deliverable)[:76]
    if deliverable:
        return deliverable
    return words[0] if len(words) == 1 or words[-1].startswith(first + ' ') else (words[0] + ' 및 ' + words[-1])[:90]


def combine(states):
    return next(iter(states)) if len(states) == 1 else 'mixed'


def add_action(bucket, label, basis, status, source, sid, project):
    data = bucket.setdefault(label, {'basis': basis, 'count': 0, 'sessions': set(), 'projects': set(),
                                    'states': set(), 'evidence': [], 'links': [], 'history': {}})
    if data['basis'] == 'skill' and basis != 'skill':
        del bucket[label]
        return add_action(bucket, label, basis, status, source, sid, project)
    if basis == 'skill' and data['basis'] != 'skill':
        return
    if data['basis'] != basis:
        data['basis'] = 'combined'
    data['count'] += 1
    data['sessions'].add(sid)
    data['projects'].add(project)
    data['states'].add(status)
    data['history'][status] = data['history'].get(status, 0) + 1
    if source not in data['evidence'] and len(data['evidence']) < 5:
        data['evidence'].append(source)


def action_rows(bucket, *, overview=False, limit=None):
    def rank(pair):
        item = pair[1]
        return item['basis'] == 'skill', -len(item['sessions']), -item['count']

    ordered = (sorted(bucket.items(), key=rank) if limit is None
               else nsmallest(limit, bucket.items(), key=rank))
    rows = []
    for label, item in ordered:
        row = dict(label=label, basis=item['basis'], count=item['count'], status=combine(item['states']))
        if row['status'] == 'mixed':
            row['history'] = item['history']
        if overview:
            row.update(sessions=len(item['sessions']), projects=len(item['projects'] - {'P00'}), links=item['links'])
        else:
            row['evidence'] = item['evidence']
        rows.append(row)
    return rows
