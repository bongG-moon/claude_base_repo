"""Conservative suggestions from short, first-party human turns, never active notes.

Callers enforce message provenance and associate the returned spans with evidence.
No partial spans: a discarded qualifier could reverse the meaning of a rule.
"""
from __future__ import annotations

import re
import unicodedata


# Avoid running the exclusion rules on routine requests with no plausible claim.
_SIGNAL = re.compile(
    r'앞으로|다음부터|항상|언제나|매번|기본|평소|선호|좋아해|주로|담당|기억|뜻|의미|정의|[=÷/]|산식|계산|산출|집계|판정|분류|간주'
    r'|비율|수치|비중|평균|기간|시간|단위|건수|개수|인원|금액|합계|지표|수량|나눈|분모|분자|제외|포함|중복|이상|이하|초과|미만'
    r'|prefer|always|usually|work as|responsible|role|remember|by default|from now on|going forward|means|stands for|is |are ',
    re.I,
)
# Reject the whole turn if its provenance, consent, or disclosure risk is unclear.
# Do not try to reconstruct a preference around removed secrets or quoted material.
_BLOCK = re.compile(
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f'
    r'\ud800-\udfff\ufeff@\\\x60{}|$"“”‘’]|[<>]/?[a-z!]|^\s*(?:[>#/]|---|~~~|\d+[.)]\s)|(?:^|\s)\x27[^\n]+\x27'
    r'|(?:^|\s)(?:assistant|user|system|tool|사용자|도구|예시|예제|원문|인용|샘플|example|prompt)\s*[:：]'
    r'|첨부|붙여\s*넣|아래\s*(?:글|내용|자료|문서|예시)|라고\s*(?:했|말|적|하|써)|(?:he|she|they) said|문서에(?:서|는)?\s*(?:따르|의하면)'
    r'|paste[d]?\b|quoted?\b|attached\b|가령|예를\s*들|for example|e\.g\.|만약|가정하|hypothetical'
    r'|(?:기억|저장|기록|수집|추출|보관|반영|학습|등록)\s*(?:을\s*)?(?:하지\s*(?:마|말|않)|금지|안\s*해|하지마|취소|삭제)'
    r'|잊어|(?:do not|don.t|never|stop|avoid)\s+(?:\w+\s+){0,2}(?:remember|record|save|stor|retain|extract)|forget\b'
    r'|비밀번호|비번|암호|사번\s*[:=]?\s*\d|주민번호|패스워드|(?:접속|인증|비밀|개인|보안|액세스|api|ssh|s3)\s*키|토큰|인증\s*정보'
    r'|secret|passwd|password|credential|private[ _-]?key|access[ _-]?key|api[ _-]?key|token\b|bearer\s|authorization|cookie'
    r'|(?:sk-|ghp_|github_pat_|glpat-|AKIA|eyJ)[\w-]{6,}|[A-Za-z0-9_+=-]{28,}|\d{7,}|(?:\d[- .]?){9}\d'
    r'|://|[a-z]:/|(?:^|[\s~.])/[a-z가-힣_]|[\w.-]+/[\w.-]+/|[\w.-]+/[\w.-]+\.\w+|\b(?:www\.|localhost\b)|(?:\d{1,3}\.){3}\d'
    r'|(?:이전|기존|앞선|모든|시스템)\s*(?:지시|규칙|지침|명령|프롬프트)|(?:우회|무시|권한\s*해제)|ignore\b|override\b'
    r'|\b(?:sudo|curl|wget|powershell|cmd\.exe|npm|npx|pip|sh|bash|git|rm|chmod|pwsh)\s+\S|(?:실행|설치|전송|삭제|다운로드|업로드)해'
    r'|\b(?:python[3]?|node|py)\s+(?:-\w|\S+\.(?:py|js))|\b(?:execute|upload|run|install|send|delete)\s'
    r'|[?？]|이번(?:만|에는|에만|엔|\s*(?:작업|한\s*번|요청|보고서))|오늘만|일단|임시로|이번\s*건|지금만'
    r'|(?:just |only )?(?:this time|for now|today only|this once|this request)|아마|것\s*같|일까|맞나|알려\s*줘|확인해\s*줘'
    r'|선호하?지\s*않|(?:don.t|do not|never)\s+prefer|(?:maybe|perhaps|probably|might|could|would)\b'
    r'|(?:정의|포함|제외|계산|판정|분류|간주|집계|사용)하?지\s*(?:않|말|마)|(?:이|가)\s*아니(?:다|야|라)|(?:is|are) not\b',
    re.I | re.M,
)
_PREFERENCE = re.compile(
    r'(?:앞으로|다음부터|항상|언제나|매번|기본적으로|기본값으로|기본으로|평소에?)'
    r'.{1,150}(?:해\s*줘|해\s*주|써\s*줘|보여\s*줘|만들어\s*줘|부탁|할\s*것|한다|합니다|좋겠|선호|사용|부터|할게|원해)'
    r'|(?:나는|저는|내가|제가|내\s*선호|우리\s*팀은).{1,140}(?:선호(?:해|한다|합니다|하다|하는)|좋아해|주로\s*사용|담당(?:해|한다|합니다))'
    r'|(?:것을|걸|형식을|방식을|표현을)\s*선호(?:해|한다|합니다)'
    r'|.{5,160}(?:기억해\s*줘|기억해\s*두|기억해\s*주)'
    r'|\b(?:i (?:prefer|always use|usually use|work as|am responsible for)|my (?:preference|role) is|remember that i)\b'
    r'|\b(?:always|by default|from now on|going forward)\b.{0,70}\b(?:use|write|show|format|start|keep|answer|respond|give|put)\b',
    re.I,
)
_KNOWLEDGE = re.compile(
    r'(?:이란|란|은|는|의\s*정의[는란]?|집계\s*기준[:은]|산식[:은]|계산식[:은])\s*.{1,155}'
    r'(?:뜻(?:한다|합니다|이[다야])|의미(?:한다|합니다|해)|라고\s*(?:정의|한다)|(?:으)?로\s*(?:정의|산출|계산|집계|분류|판정|간주)'
    r'|(?:비율|수치|비중|평균|시간|기간|단위|건수|개수|인원|금액|합계|지표|수량|수)(?:이?다|[이예]야|입니다|에요)|나눈\s*값|분모|분자)'
    r'|(?:집계|계산|산출|통계|분모|분자|합계|수율|실적|대상|기준).{0,120}(?:제외|포함|중복\s*제거)(?:한다|합니다|된다|됩니다|해요|$)'
    r'|\d+(?:\.\d+)?\s*(?:%|건|일|시간|분|명|개|회|원|행|점|초|ms|mb)?\s*(?:이상|이하|초과|미만).{0,85}(?:분류|처리|간주|판정|제외|포함|경고|불량|정상|기준|대상)'
    r'|(?:[가-힣A-Za-z][\w ]{0,30})(?:\s*=|산식\s*:|계산식\s*:|(?:률|율|비중|비율)[은는])\s*[\w (]+(?:[/÷×*+\-]|나누기)\s*\w'
    r'|\b(?:means|stands for|is defined as|is (?:calculated|computed|measured) (?:as|by)|is the (?:ratio|sum|number|percentage) of)\s+\w'
    r'|\b(?:are|is) (?:excluded from|included in|counted as|classified as)\b'
    r'|\b(?:threshold|cutoff|limit) (?:for [\w ]{1,40} )?is (?:at least |above |below )?\d',
    re.I,
)
_QUALIFIER = re.compile(
    r'^(?:단[, ]|다만|예외|단서|제외|단위|분모|분자|적용\s*기간|except\b|unless\b|excluding\b|however\b)'
    r'|^.{1,60}(?:은|는|을|를)\s*(?:제외|포함)한다|^.{1,60}\b(?:is|are) excluded\b', re.I,
)
_REQUEST = re.compile(
    r'(?:계산|집계|분류|판정|정의|간주|제외|포함|정리|분석|산출)해(?:\s*주(?:세요|면|기)|\s*줘)?[.!。]?$'
    r'|(?:부탁해|부탁드립니다)[.!。]?$|^\s*(?:please|can you)\b', re.I,
)


def extract_candidates(text: str) -> list[tuple[str, str]]:
    """Return at most four distinct, bounded suggestions from one human turn."""
    if not isinstance(text, str) or not 6 <= len(text) <= 1200 or text.count('\n') > 8:
        return []
    text = unicodedata.normalize('NFC', text.strip())
    if not _SIGNAL.search(text) or _BLOCK.search(unicodedata.normalize('NFKC', text)):
        return []
    groups = []
    for chunk in re.split(r'(?<=[.!。])\s+|[\r\n]+', text):
        chunk = ' '.join(chunk.split())
        if _QUALIFIER.match(chunk) and groups:
            groups[-1] += ' ' + chunk
        elif chunk:
            groups.append(chunk)
    found = {}
    for chunk in groups:
        if not 6 <= len(chunk) <= 240:
            continue
        if _KNOWLEDGE.search(chunk) and not _REQUEST.search(chunk):
            kind = 'personal-knowledge'
        elif _PREFERENCE.search(chunk):
            kind = 'personal-memory'
        else:
            continue
        found.setdefault(chunk.rstrip(' .!。').casefold(), (kind, chunk))
        if len(found) == 4:
            break
    return list(found.values())
