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
SURVEY_SCOPE = ("설문 화면은 제출만 받고 결과와 CSV는 앱 소유자 확인 후 표시합니다. "
                "QUICK DB 자체의 조회와 변경 권한이 소유자에게만 제한된다는 보장은 없습니다. "
                "원문을 관리자만 읽어야 하면 서버에서 권한을 검사하는 사내 API가 필요합니다.")
OWNER_FILE = "work-app-owner.txt"
OWNER_MARKER = "work-app-owner-v1"


def retention(size):
    return 365 if size <= MB else 28 if size <= 10 * MB else 7


def share_args(parser, *, direct=False):
    if direct:
        parser.set_defaults(target="quick-db", records="exclude")
    else:
        parser.add_argument("app", type=Path)
        parser.add_argument("--target", choices=("static", "quick-db", "mongodb", "postgresql", "api"),
                            default="quick-db", help="공유본 저장 방식. 기본값은 quick-db입니다.")
        parser.add_argument("--records", choices=("exclude", "separate"), default="exclude")
        parser.add_argument("--use-builtin-ui", action="store_true", help="기존 앱의 문항은 유지하고 최신 기본 화면으로 공유본 제작")
    parser.add_argument("--days", type=int)
    parser.add_argument("--db-days", type=int)
    parser.add_argument("--access", choices=("login", "public", "restricted"))
    for kind in ("team", "user", "department"):
        parser.add_argument("--" + kind, action="append", default=[])
    parser.add_argument("--shared-edit", action="store_true")
    parser.add_argument("--ack-db-scope", action="store_true", help="비민감 설문에서 QUICK DB 권한 한계를 확인한 경우에만 지정")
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
                   re.search(r"[\x00-\x1f*?<>]", v) for v in values):
                raise ValueError("접근 허용 목록에는 확인된 값만 입력하세요. 빈 값과 와일드카드는 제외합니다.")
            rules["allowed_" + name + "s"] = list(dict.fromkeys(values))
    if rules and args.access in ("public", "login"):
        raise ValueError("지정 대상과 공개 범위가 충돌합니다. --access restricted를 사용하세요.")
    if args.access == "public":
        return {}
    if not rules and args.access != "login":
        return None
    return {"login_required": True, **rules}


def inputs(args, rules, custom, survey):
    questions = []
    if rules is None:
        choices = "허용할 팀, 부서 또는 사용자" if args.access == "restricted" else "지정 팀, 부서, 사용자 또는 로그인 사용자 전체"
        if args.target == "static" and args.access != "restricted":
            choices += ", 전체 공개"
        questions.append(f"누가 앱을 열 수 있나요? {choices} 중에서 알려 주세요.")
    if args.target == "quick-db":
        if survey:
            if not args.ack_db_scope:
                questions.append(SURVEY_SCOPE + " 이 조건으로 비민감 응답을 모아도 될까요?")
        elif not args.shared_edit:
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
    days = args.days if args.days is not None else cfg.get("days", 28)
    db_days = args.db_days if args.db_days is not None else days
    if any(v is not None and v < 1 for v in (days, db_days)) or any(v is not None and v < 0 for v in (args.db_bytes, args.used_bytes)):
        raise ValueError("기간은 양수, 용량은 0 이상이어야 합니다.")
    if args.target in ("api", "mongodb", "postgresql"):
        return dict(status="needs_integration", deployed=False, target=args.target,
                    summary="사내 API의 보관 정책, 사용자 권한, 조회와 쓰기 규격을 확인한 뒤 연동하세요. DB 주소나 비밀번호를 HTML에 넣지 않습니다.",
                    next="승인된 API 명세와 값 없는 요청 및 응답 예시가 필요합니다. 로컬 앱은 계속 사용할 수 있습니다.")
    rules = access_settings(args)
    db = args.target == "quick-db"
    survey = db and cfg["kind"] == "survey"
    limits = dict(target=args.target, requestedDays=days, requestedDbDays=db_days if db else None,
                  maxDbDays=28 if db else None, records=args.records, deployed=False)
    issues = []
    if db and (db_days > 28 or (args.db_bytes or 0) > 10 * MB):
        issues.append("요청 기간 또는 예상 데이터가 QUICK DB의 최대 28일, 10MB를 넘습니다. 장기 보관용 사내 API를 검토하세요.")
    if cfg.get("privateRows") or cfg.get("sensitive") or args.private_rows or args.sensitive:
        issues.append("비공개 응답, 민감 자료와 개별 수정 권한에는 서버에서 권한을 검사하는 사내 API가 필요합니다.")
    if db and rules == {}:
        issues.append("QUICK DB 앱은 공개 배포로 준비하지 않습니다. 로그인하거나 허용된 참여자만 열도록 범위를 정하세요.")
    if survey and custom:
        retry = ("--view를 빼고 기본 화면으로 제작하세요." if args.command == "build"
                 else "문항을 유지하고 화면을 바꾸려면 share에 --use-builtin-ui를 지정하세요. 기존 로컬 앱은 그대로 둡니다.")
        issues.append("이전 버전이나 맞춤 화면에는 소유자 확인이 보장되지 않습니다. " + retry)
    if not db and (args.db_bytes is not None or args.db_days is not None or args.shared_edit or args.ack_db_scope):
        issues.append("정적 버전은 입력을 보관하지 않습니다. 기록 저장이 필요하면 저장 방식을 다시 선택하세요.")
    pending = inputs(args, rules, custom, survey) if not issues else []
    if issues or pending:
        return dict(status="review_required" if issues else "needs_input", waitForUser=True,
                    reasons=issues, questions=pending, policy=DB_POLICY if db else POLICY, **limits)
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
    metrics = dict(appBytes=size, zipBytes=len(bundle), estimatedFileDays=period, **limits)
    if issues:
        return dict(status="review_required", reasons=issues, policy=POLICY, **metrics)
    scope = ("지정 대상만 허용합니다. 실제 목록은 quick-access.json에서 확인하세요." if len(rules) > 1 else
             "로그인한 모든 사용자입니다." if rules else "공개입니다. 로그인하지 않은 사람도 열 수 있습니다.")
    data = ("이관을 별도 검토합니다. 원본은 로컬에 두고 JSON 백업, 대상 권한, 필드 대응과 중복 처리 및 복구 방법을 확인한 뒤 별도 승인으로 진행하세요."
            if args.records == "separate" else "로컬 기록은 제외합니다. 기존 QUICK 앱의 데이터는 초기화하지 않습니다.")
    db_note = SURVEY_SCOPE if survey else "참여자 모두가 자료를 열람하고 변경할 수 있습니다."
    test_note = ("테스트 응답을 제출한 뒤 참여자 계정에서 관리자 결과가 차단되고 소유자가 집계, 개별 응답과 CSV를 볼 수 있는지 확인하세요."
                 if survey else "등록 후 재조회, 수정, 삭제를 점검하고 다른 사용자에게 보이는 범위를 확인하세요.")
    rows = [
        ("전달할 파일", f"앱 이름 후보는 {cfg['name']}입니다. 기존 /quick 스킬에 이 안내와 upload 폴더를 전달하세요. "
         "웹에서는 upload.zip 하나만 선택하세요. 상위 폴더, 안내서, 로컬 앱과 백업은 올리지 마세요."),
        ("파일 보존 기간", f"요청 {days}일. 파일 {size:,}바이트, ZIP {len(bundle):,}바이트. 생성 후 약 {period}일로 예상합니다. " + POLICY),
        ("기록 보관", (f"계획 {db_days}일. " + DB_POLICY + " " + db_note +
                     " 공동 기록은 work_app_records 컬렉션에 저장합니다. 앱 이름이 달라지면 저장소도 달라집니다.") if db else
         "정적 버전입니다. 새로고침하거나 닫으면 입력이 사라지고 다른 사용자와 기록을 공유하지 않습니다."),
        ("접근 범위", scope + " 접근 파일은 페이지 GET 요청만 제한합니다. 설정이 잘못되면 공개될 수 있어 로그인 전, 허용 대상과 미허용 대상을 나눠 확인하세요."),
        ("데이터 이관", data),
        ("인증", "CLI/API 배포용 QUICK_API_TOKEN은 기존 배포 도구가 관리합니다. HTML과 ZIP에는 인증 정보를 넣지 마세요."
         + (" QUICK DB 이용 권한과 추가 설정 여부를 실제 환경에서 확인하세요." if db else "")),
        ("배포 전", "권한 파일과 소유자, 이름 충돌, 잔여 용량을 확인하세요. 기존 앱 덮어쓰기는 별도 확인하세요. 이 문서 자체는 배포나 데이터 쓰기 승인이 아닙니다."),
        ("확인할 동작", "로컬에서 파일 구성만 검사했습니다. 실제 배포와 접속은 미확인입니다. 화면과 버튼을 확인하세요."
         + (" 허가된 시험 환경에서만 " + test_note if db else ""))]
    if args.used_bytes is not None:
        rows.insert(2, ("정적 파일 사용량", f"입력한 기존 사용량 {args.used_bytes:,}바이트에 새 파일을 더하면 {args.used_bytes + size:,}바이트입니다."))
    if db:
        rows.insert(3, ("데이터 용량", ("예상 저장량을 알 수 없습니다." if args.db_bytes is None else
                      f"예상 기록 크기는 {args.db_bytes:,}바이트입니다.") + " 실제 사용량은 앱 파일 크기와 무관합니다. 기존 기록과 추가 저장 공간도 확인하세요."))
    if survey:
        rows.insert(1, ("관리자 결과 설정", f"앱 소유자가 QUICK의 /reserved/secrets/에서 본인 계정에 {OWNER_FILE} 파일을 만들고 "
                        f"내용은 {OWNER_MARKER} 한 줄만 입력하세요. 같은 파일이 있다면 용도와 내용을 먼저 확인하고 다른 파일을 덮어쓰지 마세요. "
                        "이 값은 비밀번호가 아닙니다. 앱의 허용 대상에 소유자가 포함되는지 확인하세요. "
                        "배포 주소에서 관리자 결과를 누르면 QUICK의 소유자 전용 파일 읽기로 확인한 뒤 응답을 조회합니다. " + SURVEY_SCOPE))
    rows.append(("전달 요청 예시", f"/quick {cfg['name']}의 QUICK_HANDOFF.md를 읽고 upload 폴더만 대상으로 배포 준비 상태를 확인해 줘."))
    deliverables = {"upload/" + name: raw for name, raw in files.items()}
    if survey:
        deliverables[OWNER_FILE] = OWNER_MARKER
    deliverables["upload.zip"] = bundle
    deliverables["QUICK_HANDOFF.md"] = "# QUICK 인계 안내\n\n" + "\n\n".join(f"## {k}\n\n{v}" for k, v in rows) + "\n"
    deliverables["QUICK_배포가이드.html"] = guide("QUICK 공유 준비", rows)
    root = publish(args.out or args.app / "QUICK_배포", deliverables)
    if survey:
        metrics.update(ownerFile=str(Path(root)/OWNER_FILE), serverEnforcedPrivacy=False)
    return dict(status="handoff_ready", path=str(Path(root)/"upload.zip"), guide=str(Path(root)/"QUICK_배포가이드.html"),
                handoff=str(Path(root)/"QUICK_HANDOFF.md"),
                summary=f"앱 파일은 약 {period}일로 예상합니다. " + (DB_POLICY if db else "입력은 새로고침하면 사라집니다.")
                + (f" 소유자는 QUICK Secrets에 {OWNER_FILE}을 별도 설정하세요. {SURVEY_SCOPE}" if survey else ""), **metrics)
