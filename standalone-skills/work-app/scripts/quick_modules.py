"""Choose local browser assets only. No package manager, downloads or credentials."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "assets" / "modules"
VERSIONS = {"chart": "4.4.9", "xlsx": "0.18.5", "lake": "1.0.27-alpha.1"}
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,127}")
ORIGIN = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+skhynix\.com")
FILE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,90}\.json")
XLSX_SHA = "4ef5824dad2a8e687ffaf3024df9a71c311b1b0f1499fbec0a4d50e10d2cecb6"


def arguments(parser):
    parser.add_argument("--module", action="append", choices=VERSIONS, default=[])
    parser.add_argument("--lake-table")
    parser.add_argument("--lake-columns")
    parser.add_argument("--attachments", action="store_true")
    parser.add_argument("--s3-origin")
    parser.add_argument("--s3-prefix")
    parser.add_argument("--s3-config")


def requested(args):
    return bool(args.module or args.attachments or any(x is not None for x in
                (args.lake_table, args.lake_columns, args.s3_origin, args.s3_prefix, args.s3_config)))


def options(args, cfg, rules, managed):
    if not requested(args):
        return {}
    if args.target != "quick-db":
        raise ValueError("선택 모듈과 첨부는 QUICK DB에서만 지원합니다.")
    if not managed:
        raise ValueError("선택 기능은 최신 기본 JS에 맞춤 화면을 이식한 뒤 사용하세요. 원본을 보존하고 새 폴더에 만드세요.")
    enabled = [k for k in VERSIONS if k in args.module]
    settings = {"modules": enabled} if enabled else {}
    if "chart" in enabled and not any(f["type"] in ("select", "checkbox", "multiselect") for f in cfg["fields"]):
        raise ValueError("막대 차트에 집계할 단일 선택, 복수 선택 또는 체크박스 항목이 필요합니다.")
    if "lake" in enabled:
        if cfg["kind"] == "survey" or rules is not None and len(rules) <= 1:
            raise ValueError("Lake는 소유자를 포함한 허용 목록을 지정한 비설문 앱에서만 사용하세요. 로그인 전체로 열 수 없습니다.")
        table = (args.lake_table or "").split(".")
        columns = [s.strip() for s in (args.lake_columns or "").split(",")]
        if (len(table) not in (2, 3) or not all(IDENT.fullmatch(s) for s in table+columns)
                or len(set(s.lower() for s in columns)) != len(columns)):
            raise ValueError("허가된 --lake-table 스키마.테이블과 --lake-columns 열1,열2를 영문 식별자로 지정하세요. SQL, 별표, 중복 열은 허용하지 않습니다.")
        settings["lake"] = {"table": args.lake_table, "columns": columns}
    elif args.lake_table is not None or args.lake_columns is not None:
        raise ValueError("Lake 설정에는 --module lake가 필요합니다.")
    if args.attachments:
        if cfg["kind"] == "survey":
            raise ValueError("첨부는 설문을 제외한 공동 편집 QUICK DB 앱에서만 지원합니다.")
        if any(f["id"].lower() == "attachments" for f in cfg["fields"]):
            raise ValueError("attachments는 파일 첨부를 위한 예약 필드입니다. 다른 이름으로 바꾸세요.")
        settings["attachments"] = True
    if any(x is not None for x in (args.s3_origin, args.s3_prefix, args.s3_config)):
        prefix = args.s3_prefix or ""
        if (not args.attachments or not ORIGIN.fullmatch(args.s3_origin or "") or not FILE.fullmatch(args.s3_config or "")
                or args.s3_config.lower() in {"quick-access.json", "lakehouse_config.json", "llm_api.json"}
                or len(prefix) > 768 or any(not re.fullmatch(r"[\w.-]+", part) or part in (".","..")
                                          for part in prefix.split("/"))):
            raise ValueError("S3는 --attachments와 함께 --s3-origin(경로 없는 승인된 https 사내 호스트), --s3-prefix(상대 경로), --s3-config(별도 JSON 파일명)를 모두 지정하세요.")
        settings["s3"] = {"origin": args.s3_origin, "prefix": prefix, "config": args.s3_config}
    return settings


def libraries(names, root=ROOT):
    if not names:
        return {}
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    result = {}
    for name in names:
        item = manifest.get(name) if isinstance(manifest, dict) else None
        if (name not in VERSIONS or not isinstance(item, dict) or item.get("version") != VERSIONS[name]
                or not isinstance(item.get("source"), str) or not item["source"].strip()):
            raise ValueError("브라우저 모듈 버전과 출처를 확인하세요.")
        path = root / (name + ".js")
        if name == "lake" and item.get("sha256") is None and not path.exists():
            raise MissingSDK("사내 lakes-quick 1.0.27-alpha.1 브라우저 모듈이 없습니다. 배포 권한과 호출 형식을 검토한 파일과 SHA-256이 필요합니다.")
        if not path.is_file() or path.is_symlink() or path.resolve().parent != root.resolve():
            raise ValueError(f"{name} 모듈 파일이 없거나 잘못된 경로입니다.")
        data = path.read_bytes()
        if not data or hashlib.sha256(data).hexdigest() != item.get("sha256"):
            raise ValueError(f"{name} 모듈의 SHA-256이 달라 중단했습니다. 검토한 원본을 확인하세요.")
        result["libs/" + path.name] = data
    return result


class MissingSDK(ValueError):
    """Only for the explicitly unprovisioned optional internal adapter."""


def scannable(name, raw):
    # Exact variable expressions in the reviewed SheetJS source, never a general exemption.
    if name == "libs/xlsx.js" and hashlib.sha256(raw).hexdigest() == XLSX_SHA:
        for expr in (b"Password = _JS2ANSI(password);",
                     b"o.password = crypto_CreatePasswordVerifier_Method1(sp.password).toString(16).toUpperCase();",
                     b"opts.password = options.password;"):
            raw = raw.replace(expr, b"", 1)
    return raw


def handoff(settings):
    rows, extras = [], {}
    names = settings.get("modules", [])
    if names:
        rows.append(("브라우저 모듈", ", ".join(f"{name} {VERSIONS[name]}" for name in names)
            + ". 배포 후 libs 아래의 선택한 파일이 로그인 페이지나 404 대신 JavaScript로 열리는지 확인하세요."))
    if "chart" in names:
        rows.append(("전체 집계", "차트는 전체 기록을 집계합니다. 목록의 검색 조건은 적용되지 않습니다."))
    if "xlsx" in names:
        rows.append(("엑셀 저장", "데이터 관리에서 검색 조건에 맞는 전체 페이지를 XLSX로 내려받습니다. 첨부와 Lake 조회 결과는 제외합니다. 엑셀 가져오기는 지원하지 않습니다."))
    if "lake" in names:
        extras["lakehouse_config.example.json"] = json.dumps({"user_id": "", "token": ""}, indent=2)
        rows.append(("Lake 설정", "소유자가 별도 환경에서 lakehouse_config.example.json을 lakehouse_config.json으로 복사해 user_id와 token을 채우고 본인 Secrets에 등록합니다. "
                     "소유자 권한의 데이터가 참여자에게 보일 수 있습니다. 원본의 최소 권한을 확인하고, 사용자별 권한이 필요하면 서버 API를 사용하세요. "
                     "조회 버튼으로 최대 100행만 별도 표시합니다. 실패하면 SDK, 설정 파일명, 클러스터 상태와 조회 권한을 확인하세요."))
    if settings.get("attachments"):
        rows.append(("첨부 관리", "Excel, PPT, PDF, JPG, PNG 파일당 1,000,000바이트까지 지원합니다. DB 첨부 원본은 합계 10MB 미만입니다. "
                     "Base64와 기록 전체의 UTF-8 크기, 행당 256바이트를 합산해 예상 9,500,000바이트 초과 시 중단합니다. "
                     "동시 입력, 다른 컬렉션과 서버 오버헤드는 다를 수 있습니다. 확장자 검사는 악성 파일을 검사하지 않습니다."))
    if s3 := settings.get("s3"):
        template = {"hosttype":"","endpoint":s3["origin"],"region":"","service":"s3","bucket":"","namespace":"","accessKey":"","secretKey":""}
        filename = s3["config"]
        extras[filename[:-5]+".example.json"] = json.dumps(template, indent=2)
        rows.append(("S3 설정", f"소유자가 별도 환경에서 빈 예시를 {filename}으로 복사해 승인된 설정을 채우고 본인 Secrets에 등록합니다. "
                     "파일 선택 시 저장 위치가 결정됩니다. DB와 JSON에는 S3 원본 대신 객체 키와 파일 정보만 남습니다. 이전 경로를 유지하고 원본은 별도 보관하세요. "
                     "기록 삭제, DB 만료, 연결 해제나 저장 실패 후에도 객체가 남을 수 있습니다. 읽기 URL 발급 범위, CORS, 버킷 권한과 미참조 파일 처리 정책을 확인하세요."))
    if extras:
        rows.append(("별도 등록", "http://quick.skhynix.com/reserved/secrets/ 에서 본인 사번 영역에만 등록하세요. 예시와 실제 설정 파일은 앱에 올리지 않습니다."))
    return rows, extras
