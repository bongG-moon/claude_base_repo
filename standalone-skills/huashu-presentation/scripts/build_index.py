#!/usr/bin/env python3
"""Create a Korean one-slide-at-a-time shell from the preserved Huashu shell."""
from pathlib import Path
import argparse
import hashlib
import html
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

SKILL = Path(__file__).resolve().parents[1]

# Apply before any slide bytes. Only the trusted outer shell runs JavaScript.
POLICY = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; base-uri 'none'; form-action 'none'">"""


class StaticChecks(HTMLParser):
    """Keep direct-open ZIP slides free of refresh redirects and connection hints."""
    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            value = (value or '').lower().strip()
            if tag == 'meta' and key == 'http-equiv' and value == 'refresh':
                raise ValueError('자동 이동 메타 태그를 제거하고 다시 만드세요.')
            if tag == 'link' and key == 'rel' and set(value.split()) & {'dns-prefetch','preconnect','prefetch','prerender'}:
                raise ValueError('외부 연결을 미리 여는 link 태그를 제거하세요.')


def local_path(value):
    if str(value).startswith(('\\\\', '//')) or re.match(r'^[a-zA-Z]+://', str(value)):
        raise ValueError('네트워크 경로 대신 로컬 파일을 지정하세요.')
    return Path(value).resolve()


def static_slide(markup, name=None):
    # srcdoc resolves relative URLs against the index, not the original slide.
    # Install the trusted, encoded base before locking out all subsequent bases.
    base = f'<base href="./{quote(name)}">' if name else ''
    markup = re.sub(r'^\s*<!doctype\s+html\s*>', '', markup, count=1, flags=re.I)
    return '<!doctype html><meta charset="utf-8">' + base + POLICY + markup


def build(slides, output, width=1920, height=1080, title='발표자료', *, bundle=None, assets=()):
    output = local_path(output)
    if output.exists():
        raise FileExistsError('기존 발표 화면을 덮어쓰지 않습니다. 새 출력 경로를 지정하세요.')
    if output.suffix.lower() not in {'.html','.htm'}:
        raise ValueError('출력은 새 HTML 파일이어야 합니다.')
    if width<320 or height<180:
        raise ValueError('실제 슬라이드 폭과 높이를 지정하세요.')
    items=[]
    snapshots={}
    for value in slides:
        source=local_path(value)
        if not source.is_file() or source.suffix.lower() not in {'.html','.htm'} or not source.is_relative_to(output.parent):
            raise ValueError('각 슬라이드는 발표 화면 폴더 안의 로컬 HTML이어야 합니다.')
        name = source.relative_to(output.parent).as_posix()
        snapshots[name] = source.read_text(encoding='utf-8-sig')
        checks = StaticChecks()
        checks.feed(snapshots[name])
        checks.close()
        items.append({'file':name,'label':html.escape(source.stem)})
    if not items:
        raise ValueError('--slide로 최소 한 장을 지정하세요.')
    if assets and not bundle:
        raise ValueError('--asset은 공유용 --bundle을 지정할 때 사용하세요.')
    files = {item['file'] for item in items}
    if bundle:
        bundle = local_path(bundle)
        if bundle.suffix.lower() != '.zip' or bundle.exists():
            raise ValueError('--bundle은 새 .zip 파일로 지정하세요.')
        for asset in assets:
            path = local_path(asset)
            if path.suffix.lower() not in {'.css','.png','.jpg','.jpeg','.gif','.webp','.avif','.svg','.woff','.woff2','.ttf','.otf'}:
                raise ValueError('공유 자원은 CSS, 이미지 또는 글꼴만 지정하세요.')
            if not path.is_file() or not path.is_relative_to(output.parent) or path == output:
                raise ValueError('공유 자원은 발표 폴더 안의 파일을 지정하세요.')
            files.add(path.relative_to(output.parent).as_posix())
    original=SKILL/'upstream/assets/deck_index.html'
    provenance=json.loads((SKILL/'upstream/provenance.json').read_text(encoding='utf-8'))
    expected=next(v['sha256'] for v in provenance['files'] if v['path']=='assets/deck_index.html')
    if hashlib.sha256(original.read_bytes()).hexdigest()!=expected:
        raise ValueError('보존된 Huashu 모음 화면의 해시가 출처 기록과 다릅니다.')
    source=original.read_text(encoding='utf-8')
    source=source.replace('window.DECK_WIDTH = 1920;',f'window.DECK_WIDTH = {width};')
    source=source.replace('window.DECK_HEIGHT = 1080;',f'window.DECK_HEIGHT = {height};')
    source=source.replace('// window.DECK_OVERVIEW = \'grid\';',"window.DECK_OVERVIEW = 'grid';")
    source=source.replace('<html lang="zh-CN">','<html lang="ko">')
    source=source.replace('<title>Deck · Multi-file Slide Index</title>',f'<title>{html.escape(title)}</title>')
    source=source.replace('▶ 开始演示','발표로 돌아가기').replace('⊞ 概览','전체 보기')
    source=source.replace('Overview · 点击任意页进入演示','전체 보기: 장을 선택하면 발표로 돌아갑니다')
    source=source.replace('<div class="nav-zone left"  id="navL"><div class="nav-hint">‹</div></div>',
        '<button type="button" class="nav-zone left" id="navL" aria-label="이전 장">이전</button>')
    source=source.replace('<div class="nav-zone right" id="navR"><div class="nav-hint">›</div></div>',
        '<button type="button" class="nav-zone right" id="navR" aria-label="다음 장">다음</button>')
    source=source.replace('<script>', '<script>\n// Korean presentation adapter: default to one visible slide.\nif (!/^#\\d+$/.test(location.hash)) history.replaceState(null, "", "#1");',1)
    source=source.replace("const card = document.createElement('div');", "const card = document.createElement('button'); card.type = 'button';")
    source=source.replace("ifr.src = item.file;", "ifr.tabIndex = -1; ifr.setAttribute('aria-hidden','true'); ifr.loading = 'lazy'; showStatic(ifr, item);")
    source=source.replace("if (frame.getAttribute('src') !== deck[idx].file) frame.src = deck[idx].file;",
                          "if (frame.dataset.slide !== deck[idx].file) showStatic(frame, deck[idx]);")
    source=source.replace('id="overviewBtn">전체 보기</button>', 'id="overviewBtn">전체 보기</button><button class="overview-btn print-btn" id="printDeck">전 장 인쇄</button>')
    source=source.replace('<div class="print-stack"', '<p id="printNotice">발표 화면에서 ‘전 장 인쇄’를 선택하면 모든 장이 준비된 뒤 인쇄할 수 있습니다.</p><div class="print-stack"')
    source=source.replace("if (e.key === 'p' || e.key === 'P') { window.print(); return; }",
                          "if (e.key.toLowerCase() === 'p' && !e.altKey) { e.preventDefault(); printDeck(); return; }")
    start=source.index("  window.addEventListener('beforeprint',")
    end=source.index('\n})();',start)
    source=source[:start]+"""  let printing = false;
  async function printDeck() {
    if (printing) return;
    printing = true;
    const button = document.getElementById('printDeck');
    button.disabled = true;
    button.textContent = '인쇄 준비 중';
    try {
      printStack.replaceChildren();
      await Promise.all(deck.map(item => new Promise((resolve, reject) => {
        const frame = document.createElement('iframe');
        frame.onload = resolve;
        frame.onerror = reject;
        showStatic(frame, item);
        printStack.appendChild(frame);
      })));
      document.body.classList.add('print-ready');
      window.print();
    } catch {
      button.textContent = '인쇄 자료 확인';
    } finally {
      printing = false;
      button.disabled = false;
      if (button.textContent === '인쇄 준비 중') button.textContent = '전 장 인쇄';
    }
  }
  document.getElementById('printDeck').addEventListener('click', printDeck);
  window.addEventListener('afterprint', () => {
    document.body.classList.remove('print-ready');
    printStack.replaceChildren();
  });"""+source[end:]
    # These changes affect only the newly generated presentation shell, not the
    # archived upstream source or the content HTML / PPTX conversion engine.
    overrides=f'''<style>
html,body{{font-family:"Malgun Gothic","맑은 고딕",sans-serif}}
body[data-mode="present"] #ov-grid,body[data-mode="present"] #ov-gallery{{display:none}}
.nav-zone{{top:auto;bottom:20px;width:68px;height:38px;border:0;border-radius:6px;background:#142b3a;color:white;font-family:inherit;font-size:16px}}
.nav-zone.left{{left:calc(50% - 76px)}}.nav-zone.right{{right:calc(50% - 76px)}}
.overview-btn{{opacity:1}}.counter{{opacity:1}}
#ov-grid .card,#ov-gallery .card{{padding:0;color:inherit;text-align:left;font:inherit}}
.card:focus-visible{{outline:3px solid #3867b8;outline-offset:3px}}.print-btn{{left:116px}}#printNotice{{display:none}}
@media print{{@page{{size:{width}px {height}px;margin:0}}#present-ui{{display:none!important}}body:not(.print-ready) #printNotice{{display:block}}
body.print-ready #printStack{{display:block!important}}.print-stack iframe{{width:{width}px;height:{height}px;break-after:page}}}}
</style>'''
    source=source.replace('</head>',overrides+'\n</head>',1)
    # Never load the original files into a frame, even after an on-disk edit.
    # Same-origin permits file:// images and styles; no scripts or forms.
    if source.count('showStatic(') != 3:
        raise ValueError('발표, 전체 보기, 인쇄 화면의 안전 설정을 확인할 수 없습니다.')
    documents = {name:static_slide(raw,name) for name,raw in snapshots.items()}
    def encode(value):
        return json.dumps(value, ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e')
    payload = 'window.DECK_MANIFEST = ' + encode(items) + ';\nconst documents = ' + encode(documents) + ';' + """
function showStatic(frame, item) {
  frame.setAttribute('sandbox', 'allow-same-origin');
  frame.setAttribute('referrerpolicy', 'no-referrer');
  frame.setAttribute('inert', '');
  frame.dataset.slide = item.file;
  frame.srcdoc = documents[item.file];
}"""
    source,count=re.subn(r'window\.DECK_MANIFEST\s*=\s*\[.*?\];',lambda _:payload,source,count=1,flags=re.S)
    if count!=1:
        raise ValueError('원본의 슬라이드 목록 위치를 찾지 못했습니다.')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8',newline='\n') as destination:
        destination.write(source)
    if bundle:
        bundle.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(bundle,'x',ZIP_DEFLATED) as archive:
            for name in sorted(files | {output.name}):
                if name in snapshots:
                    archive.writestr(name,static_slide(snapshots[name]))
                else:
                    archive.write(output.parent/name,name)
    return {'ok':True,'outputPath':str(output),'bundlePath':str(bundle) if bundle else None,'slideCount':len(items),'defaultView':'one-slide',
        'upstreamSourceModified':False,'visualReview':'not_verified','slideScripts':False,
        'features':['previous/next buttons','left/right keys','page counter','separate overview','all-slide print']}


def main():
    parser=argparse.ArgumentParser(description='장별 HTML을 한 화면 한 장씩 넘기는 한국어 발표 화면으로 묶습니다.')
    parser.add_argument('--slide',action='append',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--bundle',help='공유할 새 ZIP 파일')
    parser.add_argument('--asset',action='append',default=[],help='공유 ZIP에 함께 넣을 로컬 이미지, 글꼴 또는 CSS 파일')
    parser.add_argument('--width',type=int,default=1920)
    parser.add_argument('--height',type=int,default=1080)
    parser.add_argument('--title',default='발표자료')
    args=parser.parse_args()
    try:
        result=build(args.slide,args.output,args.width,args.height,args.title,bundle=args.bundle,assets=args.asset)
    except Exception as error:
        result={'ok':False,'error':str(error)}
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
