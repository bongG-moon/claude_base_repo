"""Prepare a QUICK upload or explicitly local app. Never deploy or contact a server."""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from quick_guide import prepare, scan, scan_fields, share_args
import quick_modules

ASSETS = Path(__file__).resolve().parents[1] / "assets"
# The standalone maker uses the same bootstrap. A local file, test server or
# unrelated host must never receive an SDK request or record submissions.
QUICK_BOOTSTRAP = """(() => {
  const root = document.getElementById('app');
  root.setAttribute('role', 'status');
  if (!['http:', 'https:'].includes(location.protocol) || location.host !== 'quick.skhynix.com') {
    root.textContent = 'QUICK 배포용 앱입니다. upload.zip을 QUICK에 올린 후 배포 주소에서 열어 주세요. 여기서는 입력이나 저장이 되지 않습니다.';
    return;
  }
  root.textContent = 'QUICK DB 연결을 준비하고 있습니다.';
  const sdk = document.createElement('script');
  sdk.onerror = () => {
    root.textContent = 'QUICK 연결에 실패했습니다. 배포 주소와 접속 권한을 확인한 뒤 새로고침하세요. 입력은 저장되지 않았습니다.';
  };
  sdk.onload = () => {
    if (typeof quick === 'undefined' || typeof quick?.db?.collection !== 'function') return sdk.onerror();
    root.removeAttribute('role');
    root.textContent = '';
    runQuickApp();
  };
  sdk.src = '/reserved/quick.js';
  document.head.append(sdk);
})();"""
LOCAL = {
    "memory": "일시 사용. 새로고침하거나 닫으면 사라집니다.",
    "browser": "이 브라우저에 저장합니다. 같은 프로필과 주소에서 다시 여세요. 이동, 사이트 데이터 삭제, 비공개 창 종료 시 잃을 수 있으니 JSON으로 백업하세요.",
    "sqlite": "이 PC의 .data/records.sqlite3에 저장합니다. QUICK 만료는 없습니다. 종료 후 폴더 전체를 백업하세요.",
}
PRESETS = {
    "tasks": [
        ("title", "과제명", "text"), ("owner", "담당자", "text"),
        ("status", "상태", ["대기", "진행 중", "완료"]), ("due", "마감일", "date"),
        ("memo", "진행 메모", "textarea")],
    "survey": [
        ("rating", "만족도", ["매우 만족", "만족", "보통", "아쉬움"]),
        ("comment", "의견", "textarea")],
    "collection": [("title", "항목", "text"), ("count", "수량", "number"), ("memo", "비고", "textarea")],
    "checklist": [("title", "점검 항목", "text"), ("done", "확인 완료", "checkbox"),
                  ("memo", "확인 내용", "textarea")],
}


def read_json(path):
    if path.stat().st_size > 512_000:
        raise ValueError("명세에 실제 기록을 넣지 마세요. 512KB 이하로 작성하세요.")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def label(value, limit=120):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit and not re.search(r'[\x00-\x1f]', value)


def configuration(job):
    check(isinstance(job, dict) and not job.keys() - {
        "title", "kind", "name", "description", "fields", "storage", "accent", "days", "sensitive", "privateRows"
    }, "작업 명세의 허용된 키만 사용하세요. 실제 데이터와 계정 설정은 제외하세요.")
    name, kind = job.get("name"), job.get("kind")
    check(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name)
          and not re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d|reserved", name), "name은 짧고 고유한 영문 소문자로 시작하고 숫자와 하이픈만 추가하세요.")
    check(isinstance(kind, str) and kind in PRESETS, "kind는 tasks, survey, collection, checklist 중 선택하세요.")
    desc = job.get("description", "")
    check(label(job.get("title")) and (desc == "" or label(desc, 500)), "title 또는 description 길이와 형식을 확인하세요.")
    check(isinstance(job.get("accent", ""), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", job.get("accent", "#000000")), "accent는 #RRGGBB 형식입니다.")
    check(type(job.get("days", 1)) is int and job.get("days", 1) > 0, "days는 양의 정수입니다.")
    check(all(type(job.get(k, False)) is bool for k in ("sensitive", "privateRows")), "민감 정보 및 개별 권한 요구는 true 또는 false로 표시하세요.")
    cfg = {"description": "", **job}
    if "fields" not in cfg:
        cfg["fields"] = [
            dict(id=key, label=title, required=i == 0 or key == "status",
                 **(dict(type="select", options=t) if isinstance(t, list) else dict(type=t)))
            for i, (key, title, t) in enumerate(PRESETS[kind])]
    fields = cfg["fields"]
    check(isinstance(fields, list) and 1 <= len(fields) <= 80, "fields는 1~80개 항목입니다.")
    seen = {}
    for i, f in enumerate(fields):
        msg = f"fields[{i}]"
        check(isinstance(f, dict) and not f.keys() - {"id", "label", "type", "options", "required", "showIf"},
              msg + "에 지원하지 않는 설정이 있습니다.")
        key = f.get("id")
        check(not isinstance(key, str) or key.lower() != "attachments", "attachments는 첨부용 예약 필드입니다.")
        check(isinstance(key, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", key)
              and key not in seen and key not in ("constructor", "prototype", "toString", "hasOwnProperty"),
              msg + ".id에 고유한 영문 식별자를 쓰세요.")
        check(label(f.get("label")) and type(f.get("required", False)) is bool, msg + "의 label, required를 확인하세요.")
        t = f.get("type")
        check(t in ("text", "number", "date", "select", "textarea", "checkbox", "multiselect"), msg + ".type을 확인하세요.")
        check(t != "multiselect" or kind == "survey", msg + ".multiselect는 survey 설문에서만 사용할 수 있습니다.")
        choices = f.get("options")
        if t in ("select", "multiselect"):
            low, high = (2, 30) if t == "multiselect" else (1, 200)
            check(isinstance(choices, list) and low <= len(choices) <= high
                  and all(label(x) and x == x.strip() for x in choices) and len(set(choices)) == len(choices),
                  msg + f".options에 양끝 공백 없이 120자 이내의 서로 다른 보기 {low}~{high}개를 입력하세요.")
        else:
            check("options" not in f, msg + ".options는 select와 multiselect에서만 사용할 수 있습니다.")
        if "showIf" in f:
            rule = f["showIf"]
            check(isinstance(rule, dict) and rule.keys() == {"field", "equals"} and isinstance(rule["field"], str)
                  and any(rule["equals"] == x and type(x) is type(rule["equals"]) for x in seen.get(rule["field"], [])),
                  msg + ".showIf에서 앞선 select 또는 checkbox 문항과 실제 보기 값을 지정하세요.")
        seen[key] = choices if t == "select" else ([True, False] if t == "checkbox" else [])
    check(cfg.get("storage") in (None, "quick-db", *LOCAL), "저장 방식은 quick-db, browser, sqlite, memory 중 하나입니다.")
    scan_fields(cfg)
    return cfg


def asset(name):
    return (ASSETS / name).read_text(encoding="utf-8")


def builtin_view(kind):
    """Embed just the selected workspace, including in a later QUICK export."""
    css, js = asset("ui.css"), asset("ui.js")
    js = js.replace("// @record-tools", asset("record-tools.js"))
    if kind == "collection":
        return css, js.replace("// @layout", "function installLayout() { return {}; }")
    return css + "\n" + asset(kind + ".css"), js.replace("// @layout", asset(kind + ".js"))


def render(cfg, store, css, js):
    if store == "quick-db":
        if cfg.get("attachments"):
            js = js.replace("// @attachments", asset("attachments.js"))
            css += "\n" + asset("attachments.css")
        if cfg.get("modules"):
            js = js.replace("// @optional", asset("optional.js"))
    check(not re.search(r"</style\b", css, re.I) and not re.search(r"</script\b", js, re.I),
          "화면 코드에 닫는 HTML 태그가 있습니다. 외부 문서나 스크립트를 직접 삽입하지 마세요.")
    origin = "'self'" if store in ("quick-db", "sqlite") else "'none'"
    if store == "quick-db" and cfg.get("s3"):
        origin += " " + cfg["s3"]["origin"]
    font_policy = ""
    scripts = "'unsafe-inline'" + (" 'self'" if store == "quick-db" else "")
    runtime = asset(f"store-{store}.js") + "\n" + js
    if store == "quick-db":
        tools = asset("record-tools.js")
        if cfg["kind"] != "survey" and (tools not in js or js.count("connectRecordTools(") < 2):
            runtime += "\n;(() => {\n" + tools + "\n" + asset("custom-tools.js") + "\n})();"
        runtime = QUICK_BOOTSTRAP + "\nfunction runQuickApp(){\n" + runtime + "\n}"
    cfg_js = json.dumps({**cfg, "storage": store}, ensure_ascii=False).replace("<", r"\u003c")
    accent = ":root{--accent:" + cfg["accent"] + "}" if "accent" in cfg else ""
    # Keep old snapshots reproducible. Only the new built-in view opts in to
    # the local subset, and the editable .work/ui.css stays small.
    if '"Work App KR"' in css:
        font = base64.b64encode((ASSETS / "fonts/WorkAppKR.woff2").read_bytes()).decode("ascii")
        license_text = asset("fonts/Pretendard-OFL.txt")
        font_policy = " font-src data:;"
        accent += (f'\n/* {license_text} */\n@font-face{{font-family:"Work App KR";font-weight:45 930;'
                   f'font-display:swap;src:url(data:font/woff2;base64,{font}) format("woff2")}}')
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; script-src {scripts}; style-src 'unsafe-inline'; connect-src {origin};{font_policy} img-src data: blob:">
<title>{html.escape(cfg['title'])}</title><style>{css}
{accent}</style></head><body><div id="app"></div>
<script>
'use strict';
const CONFIG = {cfg_js};
{runtime}
</script></body></html>""".encode("utf-8")


def publish(path, files):
    """Only publish a new folder, with fully prepared files."""
    path = Path(os.path.abspath(path))
    check(not os.path.lexists(path), "출력 폴더가 이미 있습니다. 기존 파일을 보존하고 --out으로 새 경로를 지정하세요.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        root = Path(tmp) / "app"
        for name, data in files.items():
            item = root / name
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(data if isinstance(data, bytes) else data.encode())
        root.rename(path)
    return str(path)


def build_app(args):
    cfg = configuration(read_json(args.job))
    storage = cfg.get("storage") or "quick-db"
    css, js = (tuple((args.view / name).read_text(encoding="utf-8-sig") for name in ("ui.css", "ui.js"))
               if args.view else builtin_view(cfg["kind"]))
    check("// @layout" not in js and "// @record-tools" not in js,
          "맞춤 화면은 먼저 생성한 앱의 .work/ui.js와 ui.css를 복사해 사용하세요.")
    if storage == "quick-db":
        args.out = args.out or Path("work-app/outputs") / cfg["name"]
        return prepare(args, cfg, bool(args.view), lambda store, options: render({**cfg, **options}, store, css, js), guide, publish,
                       managed_view=not args.view or js == builtin_view(cfg["kind"])[1])
    check(not any((quick_modules.requested(args), args.access, args.team, args.department, args.user, args.owner_included, args.ack_db_scope, args.shared_edit,
                   args.reviewed_ui, args.used_bytes is not None, args.db_bytes is not None, args.db_days is not None)),
          "로컬 저장 명세에는 QUICK 배포 옵션을 함께 지정할 수 없습니다. 공유본은 share로 따로 준비하세요.")
    if args.days is not None:
        check(args.days > 0, "사용 기간은 1일 이상이어야 합니다.")
        cfg["days"] = args.days
    if args.sensitive:
        cfg["sensitive"] = True
    if args.private_rows:
        cfg["privateRows"] = True
    page = render(cfg, storage, css, js)
    scan(page)
    files = {"index.html": page, ".work/config.json": json.dumps(cfg, ensure_ascii=False, indent=2),
             ".work/ui.css": css, ".work/ui.js": js,
             ".work/index.sha256": hashlib.sha256(page).hexdigest()}
    launcher = "index.html"
    if storage == "sqlite":
        launcher = "start.cmd"
        files["local_server.py"] = asset("local_server.py")
        files[launcher] = '@echo off\r\ncd /d "%~dp0"\r\npython -X utf8 -B local_server.py\r\nif errorlevel 1 pause\r\n'
    instructions = f"{launcher} 파일을 열어 사용하세요." + (
        " Python 3.11 이상이 필요합니다. 실행 창에서 Ctrl+C를 누르면 종료됩니다. index.html을 따로 열지 마세요." if storage == "sqlite" else "")
    usage = {
        "survey": "설문 작성에서 조건에 맞는 문항에 답하세요. 응답 결과에서 집계 기준을 바꿀 수 있습니다."
                  + (" 복수선택은 해당하는 보기를 모두 고릅니다. 한 사람이 여러 보기에 집계될 수 있습니다."
                     if any(f["type"] == "multiselect" for f in cfg["fields"]) else ""),
        "tasks": "새 과제를 등록합니다. 단계가 있는 과제는 보드에서 확인하고, 표에서 모든 항목을 비교합니다. 마감 임박은 오늘부터 3일 후까지입니다.",
        "checklist": "대상을 입력하고 판정을 고릅니다. 조건에 따라 추가 항목이 나타납니다. 점검 이력에서 건수를 눌러 기록을 걸러 보세요.",
        "collection": "자료를 등록하고 표의 열 제목을 눌러 정렬합니다.",
    }
    files["사용가이드.html"] = guide(cfg["title"] + " 사용 안내", [
        ("시작하기", instructions), ("저장 위치", LOCAL[storage]),
        ("화면 사용", usage[cfg["kind"]] if not args.view else "맞춤 화면의 입력 항목과 필수 표시를 확인하세요."),
        ("기록 관리", "항목을 입력하고 저장한 다음 검색과 필터로 확인합니다. CSV는 표 확인용이고 JSON은 로컬 백업용입니다. 삭제 전 백업하세요."),
        ("팀과 공유할 때", "이 폴더나 백업을 그대로 올리지 마세요. /work-app에 QUICK 공유본을 요청하면 기본적으로 QUICK DB를 사용하며 대상과 권한을 확인합니다. 기존 로컬 기록은 전송되지 않습니다."),
        ("보관 기간", "로컬 저장에는 QUICK 만료 기간이 적용되지 않습니다. QUICK은 사용자 전체 정적 파일 30MB 한도이며 앱 파일은 1MB 이하 365일, 1MB 초과~10MB 이하 28일, 10MB 초과 7일입니다. QUICK DB는 별도로 앱당 10MB, 최대 28일입니다.")])
    root = publish(args.out or Path("work-app/outputs") / cfg["name"], files)
    return dict(status="local_built", path=str(Path(root)/launcher), guide=str(Path(root)/"사용가이드.html"),
                storage=LOCAL[storage], browserTested=False, deployed=False)


def guide(title, rows):
    sections = "".join(f"<section><h2>{html.escape(k)}</h2><p>{html.escape(v)}</p></section>" for k, v in rows)
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>body{{max-width:800px;margin:4% auto;padding:20px;font:16px/1.65 Pretendard,'
            '"Malgun Gothic",sans-serif;letter-spacing:-.03em;color:#18233c;background:#f6f8fc;word-break:keep-all;overflow-wrap:anywhere}'
            'header{color:#3457da;font-weight:bold;letter-spacing:.07em;font-size:14px;margin-bottom:14px}h1{margin:0 0 24px;font-size:30px;line-height:1.3}'
            'section{display:grid;grid-template-columns:155px 1fr;gap:12px;border-top:1px solid #dfe5ef;padding:22px 0;break-inside:avoid}'
            'h2,p{margin:0}h2{color:#284e88;font-size:17px}main{padding:clamp(18px,4vw,36px);border:1px solid #dfe5ef;border-top:4px solid #3457da;border-radius:18px;background:white}'
            '@media(max-width:620px){section{grid-template-columns:1fr;gap:6px}h1{font-size:24px}}</style>'
            f'<header>WORK APP</header><main><h1>{html.escape(title)}</h1>{sections}</main></html>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("job", type=Path)
    build.add_argument("--view", type=Path, help="검토한 ui.css와 ui.js 폴더")
    share_args(build, direct=True)
    share_args(commands.add_parser("share"))
    for cmd in commands.choices.values():
        cmd.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        return build_app(args)
    source = args.app / ".work"
    cfg = configuration(read_json(source / "config.json"))
    css, js = ((source / name).read_text(encoding="utf-8") for name in ("ui.css", "ui.js"))
    original = (args.app / "index.html").read_bytes()
    check(cfg.get("storage") in LOCAL and original == render(cfg, cfg["storage"], css, js)
          and hashlib.sha256(original).hexdigest() == (source / "index.sha256").read_text(encoding="ascii"),
          "제작 후 원본 또는 템플릿이 변경됐습니다. 수정 내용을 검토하고 새 위치에 다시 제작하세요.")
    builtin = builtin_view(cfg["kind"])
    if args.use_builtin_ui:
        css, js = builtin
    custom = (css, js) != builtin
    return prepare(args, cfg, custom, lambda store, options: render({**cfg, **options}, store, css, js), guide, publish,
                   managed_view=js == builtin[1])


if __name__ == "__main__":
    try:
        result = main()
    except (OSError, ValueError, UnicodeError) as error:
        result = {"status": "failed", "error": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(1 if result["status"] == "failed" else 0)
