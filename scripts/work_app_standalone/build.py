"""Package a single offline app maker, using the skill's actual local renderer."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "standalone-skills/work-app/scripts"))
import work_app
sys.path.pop(0)


def presets():
    survey = work_app.configuration(dict(
        name="survey", kind="survey", title="만족도 조사",
        description="전반적인 만족도와 개선 의견을 알려 주세요.",
        fields=[
            dict(id="satisfaction", label="얼마나 만족하셨나요?", type="select", required=True,
                 options=["매우 불만족", "불만족", "보통", "만족", "매우 만족"]),
            dict(id="comment", label="어떤 점을 개선하면 좋을까요?", type="textarea"),
        ]))
    checklist = work_app.configuration(dict(
        name="checklist", kind="checklist", title="일일 점검표",
        description="점검 대상을 기록하고 이상이 있으면 조치 내용을 남기세요.",
        fields=[
            dict(id="title", label="점검 대상", type="text", required=True),
            dict(id="date", label="점검일", type="date", required=True),
            dict(id="verdict", label="점검 결과", type="select", options=["정상", "이상 있음"], required=True),
            dict(id="action", label="이상 및 조치 내용", type="textarea", required=True,
                 showIf=dict(field="verdict", equals="이상 있음")),
        ]))
    tasks = work_app.configuration(dict(
        name="tasks", kind="tasks", title="과제 관리 보드",
        description="담당자와 마감일을 정하고 과제별 진행 상태를 확인하세요."))
    collection = work_app.configuration(dict(
        name="collection", kind="collection", title="물품 수요 취합",
        description="부서별로 필요한 물품과 수량을 기록하세요.",
        fields=[
            dict(id="team", label="부서명", type="text", required=True),
            dict(id="item", label="물품명", type="text", required=True),
            dict(id="count", label="신청 수량", type="number", required=True),
            dict(id="memo", label="비고", type="textarea"),
        ]))
    return {cfg["kind"]: cfg for cfg in (survey, checklist, tasks, collection)}


def replace_once(text, target, value):
    if not target or text.count(target) != 1:
        raise ValueError("work-app 렌더링 형식이 변경되었습니다. 제작기 템플릿을 확인하세요.")
    return text.replace(target, value)


def build():
    configs = presets()
    stores = {k: work_app.asset(f"store-{k}.js") for k in ("memory", "browser")}
    pages = {}
    font = None
    for kind, cfg in configs.items():
        rendered = work_app.render(cfg, "memory", *work_app.builtin_view(kind)).decode()
        # Factor the renderer's licensed font out of the four HTML documents.
        if font is None:
            start = rendered.index("/* " + work_app.asset("fonts/Pretendard-OFL.txt"))
            font = rendered[start:rendered.index("</style>", start)]
        page = replace_once(rendered, font, "@@FONT@@")
        page = replace_once(page, stores["memory"], "@@STORE@@")
        page = replace_once(page, f"<title>{cfg['title']}</title>", "<title>@@TITLE@@</title>")
        page = replace_once(page, json.dumps(dict(cfg, storage="memory"), ensure_ascii=False), "@@CONFIG@@")
        pages[kind] = page

    bundle = json.dumps(dict(configs=configs, pages=pages, stores=stores),
                        ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (HERE / "maker.html").read_text(encoding="utf-8")
    html = replace_once(html, "@@SCRIPT@@", (HERE / "maker.js").read_text(encoding="utf-8"))
    html = replace_once(html, "@@TYPEFACE@@", font)
    return replace_once(html, "@@BUNDLE@@", bundle)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="새 HTML 파일 경로")
    out = cli.parse_args().out
    if out.suffix.lower() != ".html":
        cli.error("--out에는 .html 파일 경로를 지정하세요.")
    page = build()
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
    except FileExistsError:
        cli.error("출력 파일이 이미 있습니다. 새 경로를 지정하세요.")


if __name__ == "__main__":
    main()
