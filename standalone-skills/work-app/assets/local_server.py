"""로컬 앱 전용 실행기. 같은 폴더의 index.html과 .data/records.sqlite3만 사용한다."""
import argparse
import json
import re
import sqlite3
import uuid
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


MAX_BODY = 1_048_576
RECORDS = "/api/records"


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def multi_fields(page):
    # work_app.render embeds the configured fields as a single JSON line.
    # Read data only, never execute the page or depend on a separate .work folder.
    match = re.search(rb"\nconst CONFIG = ([^\r\n]+);\r?\n", page)
    fields = json.loads(match[1])["fields"] if match else []
    return {f["id"]: f for f in fields if f["type"] == "multiselect"}


def validate_values(values, multi):
    for key, value in values.items():
        if key in ("__proto__", "prototype", "constructor") or isinstance(value, dict):
            raise ValueError
        if isinstance(value, list) and key not in multi:
            raise ValueError
    for key, field in multi.items():
        rule = field.get("showIf")
        if rule and (type(values.get(rule["field"])) is not type(rule["equals"])
                     or values[rule["field"]] != rule["equals"]):
            if key in values:
                raise ValueError
            continue
        selected = values.get(key)
        if (not isinstance(selected, list) or (field.get("required") and not selected)
                or len(selected) > len(field["options"])
                or any(not isinstance(v, str) or v not in field["options"] for v in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError


class LocalApp(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, root):
        root = root.resolve()
        index = root / "index.html"
        self.db = root / ".data" / "records.sqlite3"
        if index.resolve() != index or self.db.resolve() != self.db:
            raise ValueError("연결된 파일을 사용할 수 없습니다.")
        self.page = index.read_bytes()
        self.multi = multi_fields(self.page)
        self.db.parent.mkdir(mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass  # 입력값과 요청 경로를 로그에 남기지 않는다.

    def reply(self, status, result):
        page = isinstance(result, bytes)
        body = result if page else encode(result)
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if page else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        origins = self.headers.get_all("Origin", [])
        return (self.headers.get_all("Host", []) == [self.server.host]
                and (origins == [self.server.origin] or (self.command == "GET" and not origins))
                and self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin")
                and not any(h in self.headers for h in ("Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto")))

    def dispatch(self):
        if not self.allowed():
            return self.reply(403, {"error": "앱 실행 창에 표시된 주소에서 열어 주세요."})
        if self.command == "GET" and self.path == "/":
            return self.reply(200, self.server.page)
        if self.command in ("GET", "POST"):
            if self.path != RECORDS:
                return self.reply(404, {"error": "해당 경로가 없습니다."})
            key = uuid.uuid4().hex if self.command == "POST" else None
        else:
            match = re.fullmatch(RECORDS + "/([0-9a-f]{32})", self.path)
            if not match:
                return self.reply(404, {"error": "항목 주소를 확인해 주세요."})
            key = match[1]
        payload = None
        if self.command != "GET":
            if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "JSON 형식만 사용할 수 있습니다."})
            sizes = self.headers.get_all("Content-Length", ["0"])
            if "Transfer-Encoding" in self.headers or len(sizes) != 1 or not re.fullmatch("[0-9]+", sizes[0]):
                raise ValueError
            size = int(sizes[0])
            if size > MAX_BODY:
                return self.reply(413, {"error": "한 번에 저장할 수 있는 크기는 1 MiB입니다."})
            if self.command == "DELETE":
                if size:
                    raise ValueError
            else:
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict) or set(data) != {"values"} or not isinstance(data["values"], dict):
                    raise ValueError
                validate_values(data["values"], self.server.multi)
                payload = encode(data["values"]).decode("utf-8")
        with closing(sqlite3.connect(self.server.db)) as db, db:
            if self.command == "GET":
                rows = db.execute("SELECT id, payload FROM records ORDER BY rowid")
                result = [{"id": rid, "values": json.loads(value)} for rid, value in rows]
            elif self.command == "POST":
                db.execute("INSERT INTO records VALUES (?, ?)", (key, payload))
                result = {"id": key, "values": data["values"]}
            elif self.command == "PUT":
                changed = db.execute("UPDATE records SET payload=? WHERE id=?", (payload, key)).rowcount
                result = {"id": key, "values": data["values"]} if changed else None
            else:
                result = {"ok": True} if db.execute("DELETE FROM records WHERE id=?", (key,)).rowcount else None
        # 성공 응답은 COMMIT이 끝난 뒤에만 보낸다.
        if result is None:
            return self.reply(404, {"error": "항목이 없습니다. 새로고침해 주세요."})
        self.reply(200, result)

    def do_GET(self):
        try:
            self.dispatch()
        except (ValueError, RecursionError):
            self.reply(400, {"error": "입력한 데이터 형식을 확인해 주세요."})
        except sqlite3.Error:
            self.reply(503, {"error": "로컬 저장소를 사용할 수 없습니다. 폴더 권한과 잠금 상태를 확인해 주세요."})
        except (ConnectionError, TimeoutError):
            pass

    do_POST = do_PUT = do_DELETE = do_GET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않습니다.")
    args = parser.parse_args()
    try:
        server = LocalApp(Path(__file__).parent)
    except (OSError, ValueError, sqlite3.Error):
        raise SystemExit("시작할 수 없습니다. index.html과 .data 폴더의 읽기 및 쓰기 권한을 확인해 주세요.") from None
    with server:
        url = server.origin + "/"
        print(url, flush=True)
        print("이 창을 열어 두세요. 종료하려면 Ctrl+C를 누르세요.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
