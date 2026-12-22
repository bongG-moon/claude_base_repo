"""Build a reproducible skills-only release from the reviewed guide and platform ZIPs."""
import argparse
from hashlib import sha256
import html
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED


ROOT = Path(__file__).resolve().parents[1]
GUIDE = "Claude_Code_스킬_가이드.html"
BUNDLE = "Claude_Code_가이드와_배포파일.zip"


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(data):
    return sha256(data).hexdigest()


def installation(rows):
    links = "".join(
        f'<li><a href="{html.escape(r["file"])}">{html.escape(r["name"])}</a>'
        f'<code>/{html.escape(r["slug"])}</code></li>' for r in rows
    )
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>독립 스킬 설치 안내</title>
<style>body{{font:16px/1.65 Pretendard,"Malgun Gothic",sans-serif;color:#18233c;background:#f6f8fc;
margin:3rem auto;padding:0 5%;max-width:860px;word-break:keep-all;overflow-wrap:anywhere}}a{{color:#284eaa}}
ul{{list-style:none;padding:0;border:1px solid #dfe5ef;background:#fff;border-radius:16px}}
li{{display:flex;justify-content:space-between;flex-wrap:wrap;padding:1rem 1.3rem;border-bottom:1px solid #edf0f7}}
code{{font-size:.92rem;overflow-wrap:anywhere}}</style>
<a href="../{GUIDE}">← 사용 예시와 기능 비교</a><h1>필요한 스킬만 설치하기</h1>
<p>전체 묶음을 푼 뒤 아래에서 필요한 ZIP을 하나 선택하세요. 이 파일만 새 폴더에 풀고
INSTALL.md에서 실행 환경과 추가 프로그램을 확인하세요.</p>
<p>Python 3.11 이상이 설치된 PC의 업무 폴더에서 PowerShell을 열고, 아래 경로를 바꾼 후 실행하세요.</p>
<code>python -X utf8 "압축해제폴더/install_skill.py"</code>
<p>현재 프로젝트 또는 내 계정 전체를 선택하고 설치 위치를 확인하세요. 같은 이름의 설치본은 덮어쓰지 않습니다.
기존 설정과 변경 사항을 먼저 백업하세요. 설치 후 Claude Code에서 아래 명령 이름을 입력하면 됩니다.</p>
<h2>독립 스킬 {len(rows)}개</h2><ul>{links}</ul>
<h2>플랫폼에 등록할 때</h2><p>원하는 개별 ZIP 원본을 선택하세요. 자동 입력된 설명, 사용 조건과 순서를 검토하고
업무 분류와 공개 범위를 직접 지정하세요. 이 묶음은 자동으로 설치하거나 등록하지 않습니다.</p></html>""".encode()


def build(directory):
    guide = (directory / GUIDE).read_bytes()
    match = re.search(rb'<script type="application/json" id="data">(.*?)</script>', guide, re.S)
    check(match and guide.count(b'bundled=false;') == 1, "Unexpected guide format")
    cards, refs, extra = json.loads(match[1])
    index = {card["id"]: card for card in cards}
    # Older guides predate the expandable ZIP details. A new guide must cover every card.
    verify_details = b'data-package-info' in guide or any("package" in card for card in cards)
    source = ROOT / "skills_zip"
    catalog = json.loads((source / "catalog.json").read_bytes())
    rows = [r for r in catalog["packages"] if r["type"] == "Skill" and not r.get("external")]
    check(not extra and len(rows) == len(cards) == len(index) and set(index) == {r["slug"] for r in rows},
          "Guide does not match current independent skills")
    check(all(k in index for ref in refs for k, *_ in ref["use"]), "Missing reference target")
    files = {}
    for r in rows:
        name = r["file"]
        card = index[r["slug"]]
        check(not r["runtimeRequired"] and re.fullmatch(r'[a-z0-9-]+\.zip', name) and
              name == card["zip"] and name not in files, name)
        raw = (source / name).read_bytes()
        check(digest(raw) == r["sha256"] and len(raw) == r["size"] == card["size"], name)
        with ZipFile(BytesIO(raw)) as z:
            meta = json.loads(z.read("ai-square.json"))
            check(z.testzip() is None and meta["workflow"]["steps"] == card["steps"]
                  and meta["requirements"] == card["req"] and meta["name"] == card["official"]
                  and meta["packageId"] == card["id"] and "SKILL.md" in z.namelist(), name)
            if verify_details:
                check(card.get("package") == {
                    "desc": meta["desc"], "usageExample": meta["usageExample"], "sha256": r["sha256"],
                }, f"Guide details differ from {name}. Check description, example and SHA-256.")
        files[name] = raw
    files["등록_설치_안내.html"] = installation(rows)
    files["SHA256SUMS.txt"] = "".join(f'{r["sha256"]}  {r["file"]}\n' for r in rows).encode()
    catalog.update(packages=rows, harnessOnly=[], managedFiles={k: digest(v) for k, v in files.items()})
    files["catalog.json"] = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode()
    entries = {GUIDE: guide.replace(b"bundled=false;", b"bundled=true;")}
    entries.update({"skills_zip/" + k: v for k, v in files.items()})
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        for name, raw in entries.items():
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw, ZIP_STORED if name.endswith(".zip") else ZIP_DEFLATED)
    with ZipFile(stream) as z:
        check(z.namelist() == list(entries) and all(z.read(k) == v for k, v in entries.items()), "Bundle mismatch")
    return stream.getvalue(), len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Reviewed outputs/skill-guide-YYYYMMDD directory")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data, count = build(args.directory)
    dest = args.directory / BUNDLE
    if args.check or dest.exists():
        check(dest.read_bytes() == data, "Bundle differs. Use a new release directory.")
    else:
        with dest.open("xb") as output:
            output.write(data)
    print(f"{count} skills, {digest(data)}  {dest}")
