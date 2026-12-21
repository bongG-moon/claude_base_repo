"""Prepare only an upload directory and offline instructions for the separate Quick skill."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

import quick_modules

MB = 1_000_000
POLICY = ("압축 전 업로드 파일 합계를 기준으로 1MB 이하 365일, 1MB 초과~10MB 이하 28일, "
          "10MB 초과 7일로 예상합니다. 사용자 전체 정적 파일 한도는 30MB입니다. "
          "보수적으로 1MB를 1,000,000바이트로 계산했습니다. 실제 산정 단위, 잔여 용량과 만료일은 QUICK에서 확인하세요.")
DB_POLICY = ("QUICK DB는 앱 이름별 최대 10MB, 최대 28일입니다. 앱 파일과 따로 관리됩니다. "
             "수정이나 재배포로 DB 기간이 연장된다고 가정하지 마세요. 만료 전에 필요한 기록을 직접 백업하세요.")
SURVEY_SCOPE = ("설문 화면은 제출만 받고 결과, CSV, 백업과 복원은 앱 소유자 확인 후 제공합니다. "
                "QUICK DB 자체의 조회와 변경 권한이 소유자에게만 제한된다는 보장은 없습니다. "
                "원문을 관리자만 읽어야 하면 서버에서 권한을 검사하는 사내 API가 필요합니다.")
SHARED_SCOPE = "참여자는 서로의 기록을 조회하고 수정하거나 삭제할 수 있습니다."
OWNER_FILE = "work-app-owner.txt"
OWNER_MARKER = "work-app-owner-v1"
SECRETS_URL = "http://quick.skhynix.com/reserved/secrets/"
AMBIGUOUS = frozenset((
    "테스트용", "테스트", "개인테스트", "개인테스트용", "개인용", "나만", "본인", "개인", "팀",
    "부서", "사용자", "전체", "모두", "로그인전체", "로그인사용자전체", "test", "testing", "demo",
    "sample", "예시", "샘플", "시험용", "연습용", "확인한팀명", "팀명", "부서명", "사번", "empno",
    "로그인한사용자전체", "모든사용자", "전체공개", "개인용테스트", "테스트용도",
))


def retention(size):
    return 365 if size <= MB else 28 if size <= 10 * MB else 7


def share_args(parser, *, direct=False):
    quick_modules.arguments(parser)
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
    parser.add_argument("--owner-included", action="store_true", help="제한 배포 시 앱 소유자도 허용 대상임을 확인한 경우에만 지정")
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
            for value in values:
                scan(value.encode())
                label = re.sub(r"[\s._-]+", "", value).casefold()
                # Never drop a suspect selector and publish the rest. An empty list
                # with login_required would expand the audience to all signed-in users.
                if not label or label in AMBIGUOUS or "," in value:
                    return None
                if name == "user" and (not re.fullmatch(r"[A-Za-z0-9._-]+", value) or not re.search(r"[0-9]", value)):
                    return None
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
        if args.team or args.user or args.department:
            questions.append("‘테스트용’, ‘개인 테스트’ 같은 목적은 권한 대상이 아닙니다. "
                             "실제 사번, 정확한 조직명(DEPT_NAME_KOR) 또는 하위 팀을 포함할 상위 부서명을 하나씩 알려 주세요. "
                             "앱 소유자도 해당 범위에 포함되나요?")
        else:
            choices = "지정 팀, 부서 또는 사용자"
            if args.access != "restricted":
                choices += ", 로그인 사용자 전체" + (", 전체 공개" if args.target == "static" else "")
            questions.append(f"누가 앱을 열 수 있나요? {choices} 중에서 알려 주세요. 제한 배포라면 소유자 포함 여부도 확인하세요.")
    elif len(rules) > 1 and not args.owner_included:
        questions.append("앱 소유자도 허용 대상에 포함되나요? 소유자 자동 예외를 가정하지 않습니다. "
                         "실제 조직명과 소속을 확인한 경우에만 --owner-included를 지정하세요.")
    if args.target == "quick-db":
        if survey:
            if not args.ack_db_scope:
                questions.append(SURVEY_SCOPE + " 이 조건으로 비민감 응답을 모아도 될까요?")
        elif not args.shared_edit:
            questions.append(SHARED_SCOPE + " 이 조건으로 공동 편집을 허용할까요? 개인별 제한이 필요하면 사내 API가 필요합니다.")
    if custom and not args.reviewed_ui:
        questions.append("사용자 지정 화면의 코드, 예시 데이터와 통신 대상을 검토해야 합니다. 검토 전에는 묶지 않습니다.")
    return questions


def scan(raw):
    if re.search(rb"(?i)-----BEGIN [\w ]*PRIVATE KEY|Bearer\s+[a-z0-9._~+/-]{6,}|"
                 rb"(?:password|api[_-]?key|secret[_-]?(?:access[_-]?)?key|access[_-]?key(?:[_-]?id)?|access[_-]?token|quick_api_token|h-api-token)"
                 rb"""["']?\s*[:=]\s*["']?[^\s"',}]{3,}|(?:mongodb(?:\+srv)?|postgres(?:ql)?)://""", raw):
        raise ValueError("앱에 인증 정보로 보이는 값이 있습니다. 원본에서 제거하고 필요한 키는 소유자가 별도로 관리하세요.")


def scan_fields(value):
    """Check free-text fields before JSON escaping obscures pasted credentials."""
    if isinstance(value, str):
        scan(value.encode())
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            scan_fields(item)


def verify_archive(raw, rules, libraries=None):
    if not isinstance(rules, dict):
        raise ValueError("공유할 범위를 먼저 확인하세요.")
    expected = {"index.html", "quick-access.json"} if rules else {"index.html"}
    libraries = libraries or {}
    if not libraries.keys() <= {"libs/" + name + ".js" for name in quick_modules.VERSIONS}:
        raise ValueError("선택하지 않은 모듈이 있습니다.")
    expected.update(libraries)
    try:
        with ZipFile(io.BytesIO(raw)) as check:
            names = check.namelist()
            if len(names) != len(expected) or set(names) != expected or check.testzip() is not None:
                raise ValueError("업로드 ZIP의 루트 파일 목록, 중복 항목 또는 CRC를 확인하세요.")
            if any(check.read(name) != data for name, data in libraries.items()):
                raise ValueError("ZIP의 모듈 파일이 검증된 원본과 다릅니다.")
            if rules:
                data = check.read("quick-access.json")
                saved = json.loads(data)
                if (saved != rules or saved.get("login_required") is not True
                        or data != json.dumps(rules, ensure_ascii=False, indent=2).encode()):
                    raise ValueError("업로드 ZIP의 접근 설정이 선택한 공개 범위와 다릅니다.")
    except (BadZipFile, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("업로드 ZIP 또는 quick-access.json이 손상되었습니다. 공유하지 말고 다시 생성하세요.") from exc


def archive(files, rules, libraries=None):
    stream = io.BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as out:
        for name, data in files.items():
            scan(quick_modules.scannable(name, data))
            out.writestr(name, data)
    raw = stream.getvalue()
    verify_archive(raw, rules, libraries)
    return raw


def prepare(args, cfg, custom, render, guide, publish, *, managed_view=False):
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
    try:
        settings = quick_modules.options(args, cfg, rules, managed_view)
    except ValueError as error:
        return dict(status="review_required", reasons=[str(error)], waitForUser=True, **limits)
    if db and (db_days > 28 or (args.db_bytes or 0) > 10 * MB):
        issues.append("요청 기간 또는 예상 데이터가 QUICK DB의 최대 28일, 10MB를 넘습니다. 장기 보관용 사내 API를 검토하세요.")
    if cfg.get("privateRows") or cfg.get("sensitive") or args.private_rows or args.sensitive:
        issues.append("비공개 응답, 민감 자료와 개별 수정 권한에는 서버에서 권한을 검사하는 사내 API가 필요합니다.")
    if db and rules == {}:
        issues.append("QUICK DB 앱은 공개 배포로 준비하지 않습니다. 로그인하거나 허용된 참여자만 열도록 범위를 정하세요.")
    if survey and custom and not managed_view:
        retry = ("--view를 빼고 기본 화면으로 제작하세요." if args.command == "build"
                 else "문항을 유지하고 화면을 바꾸려면 share에 --use-builtin-ui를 지정하세요. 기존 로컬 앱은 그대로 둡니다.")
        issues.append("이전 버전이나 맞춤 화면에는 소유자 확인이 보장되지 않습니다. " + retry)
    if not db and (args.db_bytes is not None or args.db_days is not None or args.shared_edit or args.ack_db_scope):
        issues.append("정적 버전은 입력을 보관하지 않습니다. 기록 저장이 필요하면 저장 방식을 다시 선택하세요.")
    pending = inputs(args, rules, custom, survey) if not issues else []
    if issues or pending:
        return dict(status="review_required" if issues else "needs_input", waitForUser=True,
                    reasons=issues, questions=pending, policy=DB_POLICY if db else POLICY, **limits)
    try:
        libs = quick_modules.libraries(settings.get("modules", []))
    except quick_modules.MissingSDK as error:
        return dict(status="needs_integration", summary=str(error), deployed=False, target=args.target)
    page = render("quick-db" if db else "memory", settings)
    files = {"index.html": page}
    if rules:
        files["quick-access.json"] = json.dumps(rules, ensure_ascii=False, indent=2).encode()
    files.update(libs)
    bundle = archive(files, rules, libs)
    size = sum(map(len, files.values()))
    period = retention(size)
    if size + (args.used_bytes or 0) > 30 * MB:
        issues.append("현재 사용량과 업로드 파일 합계가 사용자 전체 30MB 한도를 초과합니다. 크기를 줄이고 사용량을 확인하세요.")
    if days > period:
        issues.append(f"요청한 {days}일 동안 한 번의 업로드로는 부족합니다. 파일을 줄이거나 갱신 계획을 먼저 세우세요.")
    metrics = dict(appBytes=size, zipBytes=len(bundle), estimatedFileDays=period, **limits)
    if settings:
        metrics.update(modules=settings.get("modules", []), attachments=bool(settings.get("attachments")), s3=bool(settings.get("s3")))
    if issues:
        return dict(status="review_required", reasons=issues, policy=POLICY, **metrics)
    scope = ("지정 대상만 허용합니다. 소유자 자동 예외는 가정하지 않습니다. "
             "생성기는 조직 실재 여부와 소속을 확인할 수 없습니다. quick-access.json의 사번, 조직명(DEPT_NAME_KOR), "
             "하위 팀을 포함하는 부서명을 확인하세요. 허용 계정의 접속과 목록 밖 계정의 403 거부를 각각 확인하세요." if len(rules) > 1 else
             "팀 밖을 포함한 로그인 사용자 전체입니다. 허용 목록은 지정하지 않았습니다." if rules else
             "공개입니다. 로그인하지 않은 사람도 열 수 있습니다.")
    data = ("이관을 별도 검토합니다. 원본은 로컬에 두고 JSON 백업, 대상 권한, 필드 대응과 중복 처리 및 복구 방법을 확인한 뒤 별도 승인으로 진행하세요."
            if args.records == "separate" else "로컬 기록은 제외합니다. 기존 QUICK 앱의 데이터는 초기화하지 않습니다.")
    db_note = SURVEY_SCOPE if survey else SHARED_SCOPE
    test_note = ("가상 응답을 제출하고 소유자가 집계, CSV와 데이터 관리를 사용할 수 있는지 확인하세요. "
                 "일반 참여자와 소유자 확인 실패 시에는 결과와 데이터 관리가 보이지 않아야 합니다."
                 if survey else "두 계정에서 가상 기록을 등록하고 수정한 뒤 새로고침해 두 화면의 기록이 일치하는지 확인하세요.")
    rows = [
        ("전달할 파일", f"앱 이름 후보는 {cfg['name']}입니다. 기존 /quick 스킬에 이 안내와 upload 폴더를 전달하세요. "
         "웹에는 upload.zip 하나만 올리세요. " + ("최상위에 index.html과 quick-access.json이 있습니다. " if rules else "")
         + "상위 폴더, 안내서, 로컬 앱과 백업은 올리지 마세요."),
        ("파일 보존 기간", f"요청 {days}일. 파일 {size:,}바이트, ZIP {len(bundle):,}바이트. 생성 후 약 {period}일로 예상합니다. " + POLICY),
        ("기록 보관", (f"계획 {db_days}일. " + DB_POLICY + " " + db_note +
                     " 공동 기록은 앱별 PostgreSQL의 work_app_records 컬렉션에 저장합니다. 앱 이름을 바꾸면 기존 기록은 따라오지 않습니다.") if db else
         "정적 버전입니다. 새로고침하거나 닫으면 입력이 사라지고 다른 사용자와 기록을 공유하지 않습니다."),
        ("접근 범위", scope + (" 접근 설정은 웹앱 GET 요청만 제한하고 DB의 개별 기록 권한을 보장하지 않습니다. "
                         "로그인 전에는 로그인 화면으로 이동하고 로그인 후에는 앱이 열리는지 확인하세요." if rules else "")),
        ("데이터 이관", data),
        ("인증", "CLI/API 배포용 QUICK_API_TOKEN은 기존 배포 도구가 관리합니다. 키와 토큰은 채팅, HTML, ZIP, DB 또는 로그에 넣지 마세요."
         + (" QUICK DB용 인증 JSON은 필요 없습니다. quick-access.json은 ZIP 내부 접근 설정이며 백업 JSON은 데이터입니다. "
            "둘 다 Secrets에 등록하지 마세요." if db else "")),
        ("배포 전", "앱 이름과 권한, 잔여 용량과 만료일을 확인하세요. 동일한 이름으로 덮어쓰기 전에는 대상 앱과 백업을 확인하세요. "
         "설문 문항이나 선택지를 바꾸면 과거 자료를 읽지 못할 수 있어 별도 앱 이름을 권장합니다."),
        ("확인할 동작", "로컬에서 파일 구성만 검사했습니다. 실제 배포와 접속은 미확인입니다. 화면과 버튼을 확인하세요."
         + (" 허가된 시험 환경에서만 " + test_note if db else ""))]
    if args.used_bytes is not None:
        rows.insert(2, ("정적 파일 사용량", f"입력한 기존 사용량 {args.used_bytes:,}바이트에 새 파일을 더하면 {args.used_bytes + size:,}바이트입니다."))
    if db:
        rows.insert(3, ("데이터 용량", ("예상 저장량을 알 수 없습니다." if args.db_bytes is None else
                      f"예상 기록 크기는 {args.db_bytes:,}바이트입니다.") + " 실제 사용량은 앱 파일 크기와 무관합니다. 기존 기록과 추가 저장 공간도 확인하세요."))
        rows.extend([
            ("CSV와 백업", "CSV는 검색과 필터에 맞는 모든 페이지를 저장합니다. 전체 JSON 백업은 필터와 관계없이 DB를 다시 조회해 내려받습니다. "
             "자동 보관되지 않습니다. 승인된 위치에 직접 보관하세요."),
            ("복원", "같은 앱 이름과 같은 양식의 JSON만 빈 DB에 복원합니다. 다른 사용자 입력을 멈추고 대상과 건수를 확인하세요. "
             "기존 기록을 삭제하거나 병합하지 않습니다. ID는 다시 생성됩니다. 일부만 저장될 수 있으니 실패하면 재시도 전에 실제 DB를 재조회하세요."),
            ("권한이 더 필요할 때", "작성자만 수정하거나 원문을 관리자만 읽어야 하는 경우, 민감 자료에는 서버에서 권한을 확인하는 승인된 사내 API가 필요합니다. "
             "장기 보관과 대용량은 사내 API 또는 승인된 S3의 읽기 권한과 보존 정책을 별도로 검토하세요. 기밀 백업은 자동 전송하지 않습니다.")])
    if rules:
        rows.append(("403 오류", "‘Forbidden : Not allowed user. (edit quick-access.json)’는 앱 접근 대상이 일치하지 않는다는 뜻입니다. "
                     "DB 오류나 압축 해제 실패와 구별하세요. 허용 목록과 실제 소속, 소유자 포함 여부를 확인하세요. "
                     "‘테스트용’ 같은 목적을 조직명에 쓰지 마세요. HTML만 올리거나 설정 JSON이 누락 또는 손상되면 공개될 수 있습니다. "
                     "공유를 멈추고 확인한 권한으로 ZIP을 다시 만드세요."))
    if survey:
        rows.insert(1, ("관리자 결과 설정", f"앱 소유자가 {SECRETS_URL} 에서 본인 사번 영역에 별도 파일 {OWNER_FILE}을 만들고 "
                        f"내용은 {OWNER_MARKER} 한 줄만 입력하세요. 같은 파일이 있다면 용도와 내용을 먼저 확인하고 다른 파일을 덮어쓰지 마세요. "
                        "이 값은 공개된 확인 문구입니다. 앱의 허용 대상에 소유자가 포함되는지 확인하세요. "
                        "배포 주소에서 관리자 결과를 누르면 QUICK의 소유자 전용 파일 읽기로 확인한 뒤 응답을 조회합니다. " + SURVEY_SCOPE))
    extra_rows, extras = quick_modules.handoff(settings)
    rows.extend(extra_rows)
    rows.append(("전달 요청 예시", f"/quick {cfg['name']}의 QUICK_HANDOFF.md를 읽고 upload 폴더만 대상으로 배포 준비 상태를 확인해 줘."))
    deliverables = {"upload/" + name: raw for name, raw in files.items()}
    deliverables.update(extras)
    if survey:
        deliverables[OWNER_FILE] = OWNER_MARKER
    deliverables["upload.zip"] = bundle
    deliverables["QUICK_HANDOFF.md"] = "# QUICK 인계 안내\n\n" + "\n\n".join(f"## {k}\n\n{v}" for k, v in rows) + "\n"
    deliverables["QUICK_배포가이드.html"] = guide("QUICK 공유 준비", rows)
    root = publish(args.out or args.app / "QUICK_배포", deliverables)
    if extras:
        metrics["examples"] = [str(Path(root) / name) for name in extras]
    if survey:
        metrics.update(ownerFile=str(Path(root)/OWNER_FILE), serverEnforcedPrivacy=False)
    return dict(status="handoff_ready", path=str(Path(root)/"upload.zip"), guide=str(Path(root)/"QUICK_배포가이드.html"),
                handoff=str(Path(root)/"QUICK_HANDOFF.md"),
                summary=f"앱 파일은 약 {period}일로 예상합니다. " + (DB_POLICY if db else "입력은 새로고침하면 사라집니다.")
                + (f" 소유자는 QUICK Secrets에 {OWNER_FILE}을 별도 설정하세요. {SURVEY_SCOPE}" if survey else
                   " " + SHARED_SCOPE if db else ""), **metrics)
