"""Prepare only an upload directory and offline instructions for the separate Quick skill."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

MB = 1_000_000
POLICY = ("압축 전 업로드 파일 합계를 기준으로 1MB 이하 365일, 1MB 초과~10MB 이하 28일, "
          "10MB 초과 7일로 예상합니다. 사용자 전체 정적 파일 한도는 30MB입니다. "
          "보수적으로 1MB를 1,000,000바이트로 계산했습니다. 실제 산정 단위, 잔여 용량과 만료일은 QUICK에서 확인하세요.")
DB_POLICY = ("QUICK DB는 앱 이름별 최대 10MB, 최대 28일입니다. 앱 파일과 따로 관리됩니다. "
             "재배포로 앱 파일 보존 기간이 연장돼도 DB 기간 연장을 전제하지 마세요. 만료 전에 필요한 기록을 별도 보관하세요.")


def retention(size):
    return 365 if size <= MB else 28 if size <= 10 * MB else 7


def share_args(parser):
    parser.add_argument("app", type=Path)
    parser.add_argument("--target", choices=("static", "quick-db", "mongodb", "postgresql", "api"))
    parser.add_argument("--days", type=int)
    parser.add_argument("--db-days", type=int)
    parser.add_argument("--records", choices=("exclude", "separate"))
    parser.add_argument("--access", choices=("login", "public", "restricted"))
    for kind in ("team", "user", "department"):
        parser.add_argument("--" + kind, action="append", default=[])
    parser.add_argument("--shared-edit", action="store_true")
    parser.add_argument("--private-rows", action="store_true")
    parser.add_argument("--sensitive", action="store_true")
    parser.add_argument("--reviewed-ui", action="store_true")
    parser.add_argument("--db-bytes", type=int)
    parser.add_argument("--used-bytes", type=int)


def access_settings(args):
    rules = {}
    for name in ("team", "user", "department"):
        values = getattr(args, name)
        if values:
            if any(not v.strip() or v != v.strip() or len(v) > 100 or
                   re.search(r"[\x00-\x1f*<>]", v) for v in values):
                raise ValueError("접근 허용 목록에는 확인된 값만 입력하세요. 빈 값과 와일드카드는 제외합니다.")
            rules["allowed_" + name + "s"] = list(dict.fromkeys(values))
    if rules and args.access in ("public", "login"):
        raise ValueError("지정 대상과 공개 범위가 충돌합니다. --access restricted를 사용하세요.")
    if args.access == "public":
        return {}
    if not rules and args.access != "login":
        return None
    return {"login_required": True, **rules}


def inputs(args, days, rules, custom, db_issues):
    questions = []
    if not args.target:
        suggested = (" ".join(db_issues) if db_issues else
                     "단기 공동 기록은 QUICK DB, 저장 없는 도구는 정적 앱을 권합니다.")
        questions.append(f"공유 후 기록을 어떻게 저장할까요? {suggested} QUICK DB는 앱당 10MB, 최대 28일입니다.")
    if not days:
        questions.append("앱을 며칠 동안 쓸까요?" if args.target == "static" else
                         "앱과 기록이 모두 필요한 기간은 며칠인가요? 기간이 다르면 각각 알려주세요.")
    if rules is None:
        questions.append("누가 앱을 열 수 있나요? 지정 팀이나 사용자, 로그인 사용자 전체, 공개 중 선택해 주세요.")
    if not args.records:
        questions.append("기존 로컬 기록은 제외할까요, 별도 이관 검토가 필요할까요? 업로드 파일에는 기록을 넣지 않습니다.")
    if args.target == "quick-db" and not db_issues and not args.shared_edit:
        questions.append("모든 참여자가 모든 기록을 열람하고 변경할 수 있는 공동 기록인가요? 개인별 제한이 필요하면 사내 API가 필요합니다.")
    if custom and not args.reviewed_ui:
        questions.append("사용자 지정 화면의 코드, 예시 데이터와 통신 대상을 검토해야 합니다. 검토 전에는 묶지 않습니다.")
    return questions


def scan(raw):
    if re.search(rb"(?i)-----BEGIN [\w ]*PRIVATE KEY|Bearer\s+[a-z0-9._~+/-]{6,}|"
                 rb"(?:password|api[_-]?key|secret[_-]?key|access[_-]?token|quick_api_token|h-api-token)"
                 rb"""["']?\s*[:=]\s*["']?[^\s"',}]{3,}|(?:mongodb(?:\+srv)?|postgres(?:ql)?)://""", raw):
        raise ValueError("앱에 인증 정보로 보이는 값이 있습니다. 원본에서 제거하고 필요한 키는 소유자가 별도로 관리하세요.")


def archive(files):
    stream = io.BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as out:
        for name, data in files.items():
            scan(data)
            out.writestr(name, data)
    with ZipFile(stream) as check:
        if check.testzip() or set(check.namelist()) != set(files):
            raise ValueError("업로드 ZIP의 파일 목록이나 내용이 일치하지 않습니다.")
        if "quick-access.json" in files and json.loads(check.read("quick-access.json")).get("login_required") is not True:
            raise ValueError("로그인 제한 설정을 확인하세요.")
    return stream.getvalue()


def prepare(args, cfg, custom, render, guide, publish):
    days = args.days if args.days is not None else cfg.get("days")
    db_days = args.db_days if args.db_days is not None else days
    if any(v is not None and v < 1 for v in (days, db_days)) or any(v is not None and v < 0 for v in (args.db_bytes, args.used_bytes)):
        raise ValueError("기간은 양수, 용량은 0 이상이어야 합니다.")
    if args.target in ("api", "mongodb", "postgresql"):
        return dict(status="needs_integration", deployed=False, target=args.target,
                    summary="사내 API의 보관 정책, 사용자 권한, 조회와 쓰기 규격을 확인한 뒤 연동하세요. DB 주소나 비밀번호를 HTML에 넣지 않습니다.",
                    next="승인된 API 명세와 값 없는 요청 및 응답 예시가 필요합니다. 로컬 앱은 계속 사용할 수 있습니다.")
    rules = access_settings(args)
    db = args.target == "quick-db"
    db_issues = []
    if (db_days or 0) > 28 or (args.db_bytes or 0) > 10 * MB:
        db_issues.append("요청 기간 또는 예상 데이터가 QUICK DB의 최대 28일, 10MB를 넘습니다. 장기 보관용 사내 API를 검토하세요.")
    if cfg.get("privateRows") or cfg.get("sensitive") or args.private_rows or args.sensitive:
        db_issues.append("비공개 응답, 민감 자료와 개별 수정 권한에는 서버에서 권한을 검사하는 사내 API가 필요합니다.")
    if rules == {}:
        db_issues.append("공동 편집 데이터는 공개 배포로 준비하지 않습니다. 참여자 범위를 확인하세요.")
    issues = db_issues.copy() if db else []
    if args.target == "static" and (args.db_bytes or args.db_days or args.shared_edit):
        issues.append("정적 버전은 입력을 보관하지 않습니다. 기록 저장이 필요하면 저장 방식을 다시 선택하세요.")
    pending = inputs(args, days, rules, custom, db_issues) if not issues else []
    if issues or pending:
        return dict(status="review_required" if issues else "needs_input", waitForUser=True, deployed=False,
                    reasons=issues, questions=pending, policy=POLICY)
    page = render("quick-db" if db else "memory")
    files = {"index.html": page}
    if rules:
        files["quick-access.json"] = json.dumps(rules, ensure_ascii=False, indent=2).encode()
    bundle = archive(files)
    size = sum(map(len, files.values()))
    period = retention(size)
    if size + (args.used_bytes or 0) > 30 * MB:
        issues.append("현재 사용량과 업로드 파일 합계가 사용자 전체 30MB 한도를 초과합니다. 크기를 줄이고 사용량을 확인하세요.")
    if days > period:
        issues.append(f"요청한 {days}일 동안 한 번의 업로드로는 부족합니다. 파일을 줄이거나 갱신 계획을 먼저 세우세요.")
    metrics = dict(appBytes=size, zipBytes=len(bundle), estimatedFileDays=period,
                   maxDbDays=28 if db else None, requestedDays=days, requestedDbDays=db_days if db else None, deployed=False)
    if issues:
        return dict(status="review_required", reasons=issues, policy=POLICY, **metrics)
    scope = ("지정 대상만 허용합니다. 실제 목록은 quick-access.json에서 확인하세요." if len(rules) > 1 else
             "로그인한 모든 사용자입니다." if rules else "공개입니다. 로그인하지 않은 사람도 열 수 있습니다.")
    data = ("이관을 별도 검토합니다. 원본은 로컬에 두고 JSON 백업, 대상 권한, 필드 대응과 중복 처리 및 복구 방법을 확인한 뒤 별도 승인으로 진행하세요."
            if args.records == "separate" else "로컬 기록은 제외합니다. 기존 QUICK 앱의 데이터는 초기화하지 않습니다.")
    rows = [
        ("전달할 파일", f"앱 이름 후보는 {cfg['name']}입니다. 기존 /quick 스킬에 이 안내와 upload 폴더를 전달하세요. "
         "웹에서는 upload.zip 하나만 선택하세요. 상위 폴더, 안내서, 로컬 앱과 백업은 올리지 마세요."),
        ("파일 보존 기간", f"요청 {days}일. 파일 {size:,}바이트, ZIP {len(bundle):,}바이트. 생성 후 약 {period}일로 예상합니다. " + POLICY),
        ("기록 보관", (f"요청 {db_days}일. " + DB_POLICY + " 참여자 모두가 자료를 열람하고 변경할 수 있습니다. "
                     "공동 기록은 work_app_records 컬렉션에 저장합니다. 앱 이름이 달라지면 저장소도 달라집니다.") if db else
         "정적 버전입니다. 새로고침하거나 닫으면 입력이 사라지고 다른 사용자와 기록을 공유하지 않습니다."),
        ("접근 범위", scope + " 접근 파일은 페이지 GET 요청만 제한합니다. 설정이 잘못되면 공개될 수 있어 로그인 전, 허용 대상과 미허용 대상을 나눠 확인하세요."),
        ("데이터 이관", data),
        ("인증", "CLI/API 배포용 QUICK_API_TOKEN은 기존 배포 도구가 관리합니다. 앱 실행용 별도 연동 Secret은 지정하지 않았습니다."
         + (" QUICK DB 이용 권한과 추가 설정 여부를 실제 환경에서 확인하세요." if db else "")),
        ("배포 전", "권한 파일과 소유자, 이름 충돌, 잔여 용량을 확인하세요. 기존 앱 덮어쓰기는 별도 확인하세요. 이 문서 자체는 배포나 데이터 쓰기 승인이 아닙니다."),
        ("확인할 동작", "로컬에서 파일 구성만 검사했습니다. 실제 배포와 접속은 미확인입니다. 화면과 버튼을 확인하세요."
         + (" 허가된 시험 환경에서만 등록 후 재조회, 수정, 삭제를 점검하고 다른 사용자에게 보이는 범위를 확인하세요." if db else ""))]
    if args.used_bytes is not None:
        rows.insert(2, ("정적 파일 사용량", f"입력한 기존 사용량 {args.used_bytes:,}바이트에 새 파일을 더하면 {args.used_bytes + size:,}바이트입니다."))
    if db:
        rows.insert(3, ("데이터 용량", ("예상 저장량을 알 수 없습니다." if args.db_bytes is None else
                      f"예상 기록 크기는 {args.db_bytes:,}바이트입니다.") + " 실제 사용량은 앱 파일 크기와 무관합니다. 기존 기록과 추가 저장 공간도 확인하세요."))
    rows.append(("전달 요청 예시", f"/quick {cfg['name']}의 QUICK_HANDOFF.md를 읽고 upload 폴더만 대상으로 배포 준비 상태를 확인해 줘."))
    deliverables = {"upload/" + name: raw for name, raw in files.items()}
    deliverables["upload.zip"] = bundle
    deliverables["QUICK_HANDOFF.md"] = "# QUICK 인계 안내\n\n" + "\n\n".join(f"## {k}\n\n{v}" for k, v in rows) + "\n"
    deliverables["QUICK_배포가이드.html"] = guide("QUICK 공유 준비", rows)
    root = publish(args.out or args.app / "QUICK_배포", deliverables)
    return dict(status="handoff_ready", path=str(Path(root)/"upload.zip"), guide=str(Path(root)/"QUICK_배포가이드.html"),
                handoff=str(Path(root)/"QUICK_HANDOFF.md"), records=args.records,
                summary=f"앱 파일은 약 {period}일로 예상합니다. " + (DB_POLICY if db else "입력은 새로고침하면 사라집니다."), **metrics)
