"""Package a single offline app maker, using the skill's actual local renderer."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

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
            dict(id="topics", label="어떤 점이 좋았나요?", type="multiselect",
                 options=["내용 구성", "실습 기회", "진행 방식", "자료 활용도"]),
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
    stores = {k: work_app.asset(f"store-{k}.js") for k in ("memory", "browser", "quick-db")}
    views = {kind: work_app.builtin_view(kind) for kind in configs}
    # Use the skill's actual CSP and SDK loader for both output modes. Keep the
    # offline preview isolated from the QUICK shell and share one font payload.
    shells = {}
    cfg = configs["survey"]
    css, js = views["survey"]
    font = None
    for storage in ("memory", "quick-db"):
        rendered = work_app.render(cfg, storage, css, js).decode()
        # Factor the renderer's licensed font out of the four HTML documents.
        if font is None:
            start = rendered.index("/* " + work_app.asset("fonts/Pretendard-OFL.txt"))
            font = rendered[start:rendered.index("</style>", start)]
        page = replace_once(rendered, font, "@@FONT@@")
        page = replace_once(page, stores[storage], "@@STORE@@")
        page = replace_once(page, css, "@@CSS@@")
        page = replace_once(page, js, "@@VIEW@@")
        page = replace_once(page, f"<title>{cfg['title']}</title>", "<title>@@TITLE@@</title>")
        page = replace_once(page, json.dumps(dict(cfg, storage=storage), ensure_ascii=False), "@@CONFIG@@")
        shells[storage] = page

    bundle = json.dumps(dict(configs=configs, shells=shells, views=views, stores=stores),
                        ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (HERE / "maker.html").read_text(encoding="utf-8")
    script = "\n".join((HERE / name).read_text(encoding="utf-8")
                       for name in ("questions.js", "upload.js", "sharing.js", "maker.js"))
    html = replace_once(html, "@@SCRIPT@@", script)
    html = replace_once(html, "@@TYPEFACE@@", font)
    return replace_once(html, "@@BUNDLE@@", bundle)


def package(out, page):
    """Reproducible two-file bundle containing no project data or test responses."""
    guide = """Work App 이용 안내

1. 압축을 풀고 Work-App.html을 최신 Chrome이나 Edge로 엽니다. 설치나 로그인이 필요 없습니다.
2. 설문, 점검, 과제 관리, 자료 취합 중 하나를 고릅니다. 설문 외 양식에서는 기존 항목의 이름을 수정할 수 있습니다.
3. 설문에서는 문항을 클릭해 질문과 유형, 필수 여부를 정합니다. 객관식은 단일 선택 또는 복수 선택, 주관식은 단답형 또는 장문형을 고릅니다. 숫자와 날짜 입력도 가능합니다.
4. 문항 추가로 새 질문을 만들거나 복제 후 고칩니다. 화살표로 순서를 바꿉니다. 삭제한 마지막 문항은 되돌릴 수 있습니다. 문항은 1~80개이며 복수 선택은 보기 2~30개를 지원합니다.
5. 모든 앱은 QUICK DB가 기본입니다. 미리보기는 로컬 연습용입니다. 미리보기 입력은 다운로드 파일에 포함되지 않습니다.
6. QUICK 공유 설정에서 대상과 기록 범위를 확인한 후 upload.zip만 QUICK에 올립니다. 다른 설문과 이름이 겹치지 않게 새 앱 이름을 쓰세요. 제작기 ZIP, 확인 파일, 원본이나 백업은 앱에 올리지 마세요.
7. 로그인 전체를 고르면 팀 밖에서도 접속합니다. 제한 배포는 실제 사번, 조직명 또는 상위 부서명과 소유자 포함 여부를 확인하세요. ‘테스트용’은 조직명이 아닙니다. 403에 quick-access.json이 언급되면 허용 목록과 소속을 확인하세요. 설정을 빼고 HTML만 올리면 공개될 수 있습니다.

데이터 관리
검색 결과 CSV는 검색과 필터에 맞는 모든 페이지를 저장합니다. 전체 JSON 백업은 저장소를 다시 조회해 전체 기록을 내려받습니다. 자동 보관되지 않습니다. 앱 이름을 바꾸면 기존 기록이 따라오지 않습니다. 같은 이름으로 다시 올리기 전 백업하세요. 재배포로 DB 보존 기간이 연장된다고 가정하지 마세요.
복원은 같은 이름과 같은 양식의 빈 저장소에서만 가능합니다. 다른 입력을 중지하고 앱 이름과 건수를 확인하세요. 새 ID로 순서대로 저장합니다. 중단되면 일부만 저장될 수 있으니 다시 시도하기 전에 새로고침하고 실제 목록을 확인하세요.
일반 공동 편집에는 별도 인증 파일이 없습니다. quick-access.json은 ZIP 안에 둡니다. 이 파일과 백업 JSON은 Secrets에 등록하지 마세요.

공유 설문
공유 URL로 제출한 응답은 앱별 QUICK DB에 저장됩니다. 응답 화면은 기존 응답을 불러오지 않습니다. QUICK DB는 앱당 10MB, 최대 28일입니다. 자료가 필요하면 만료 전에 CSV로 내려받으세요. 앱 파일 보존 기간과 DB 보존 기간은 다릅니다.
앱 소유자는 QUICK의 Secrets 관리에서 본인 계정에 work-app-owner.txt 파일을 만들고 내용에 work-app-owner-v1 을 입력합니다. 비밀번호나 토큰을 입력하지 마세요. 이 문구는 공개된 확인용 표시입니다. 소유자만 읽을 수 있는 파일인지 QUICK이 확인해야 합니다.
등록 경로는 http://quick.skhynix.com/reserved/secrets/ 입니다. 배포된 설문의 관리자 결과에서 소유자 확인에 성공하면 집계, 개별 응답, CSV, 백업과 복원이 열립니다. 복수 선택 비율의 합계는 100%를 넘을 수 있습니다. 실제 공유 전 소유자와 일반 참여자의 접근 범위를 확인하세요.
이 확인은 앱 화면에만 적용됩니다. QUICK DB 자체의 조회 및 변경 권한을 제한하지 않습니다. 비공개 설문, 민감한 자료, 관리자만 원문을 읽어야 하는 업무는 서버가 권한을 검사하는 별도 사내 API를 사용하세요.
설문 외 앱은 참여자가 모든 기록을 보고 수정하거나 삭제할 수 있는 공동 기록용입니다.

로컬 HTML을 직접 선택했을 때
브라우저 저장은 같은 PC와 브라우저의 같은 파일에서 사용하세요. 파일 이동이나 브라우저 데이터 삭제 전에 데이터 관리에서 JSON으로 백업하세요. 복원에는 백업을 만든 앱이 필요합니다.
임시 사용은 새로고침하거나 앱을 닫으면 입력한 기록이 사라집니다. 다시 내려받을 때마다 별도의 빈 앱으로 시작합니다.
로컬 HTML은 QUICK 서버에 연결하지 않습니다. 파일만 전달해서는 응답이 모이지 않습니다.
"""
    with ZipFile(out, "x") as archive:
        for filename, data in (("Work-App.html", page.encode("utf-8")),
                               ("사용안내.txt", guide.replace("\n", "\r\n").encode("utf-8-sig"))):
            entry = ZipInfo(filename)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, ZIP_DEFLATED)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="새 HTML 파일 경로")
    cli.add_argument("--zip", action="store_true", help="같은 폴더에 사용 안내가 담긴 ZIP도 생성")
    args = cli.parse_args()
    out = args.out
    bundle = out.with_name("work-app-standalone.zip")
    if args.zip and bundle.exists():
        cli.error("배포 ZIP이 이미 있습니다. 새 폴더를 지정하세요.")
    if out.suffix.lower() != ".html":
        cli.error("--out에는 .html 파일 경로를 지정하세요.")
    page = build()
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
        if args.zip:
            package(bundle, page)
    except FileExistsError:
        cli.error("출력 파일이 이미 있습니다. 새 경로를 지정하세요.")


if __name__ == "__main__":
    main()
