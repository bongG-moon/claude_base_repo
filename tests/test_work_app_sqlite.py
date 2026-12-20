"""Loopback-only integration tests for the optional work-app SQLite runner."""
import http.client
import importlib.util
import json
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "standalone-skills/work-app/assets/local_server.py"
spec = importlib.util.spec_from_file_location("work_app_sqlite_server", SOURCE)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class WorkAppSQLite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.index = self.root / "index.html"
        self.index.write_text("<h1>업무</h1>", encoding="utf-8")

    @contextmanager
    def running(self):
        with server.LocalApp(self.root) as self.app:
            thread = threading.Thread(target=self.app.serve_forever, args=(0.01,))
            thread.start()
            try:
                yield
            finally:
                self.app.shutdown()
                thread.join(timeout=5)

    def request(self, method="GET", path="/api/records", body=None, status=200, headers=None):
        conn = http.client.HTTPConnection(*self.app.server_address, timeout=3)
        try:
            if headers is None:
                headers = {} if method == "GET" else {"Origin": self.app.origin, "Content-Type": "application/json"}
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            conn.request(method, path, raw, headers)
            res = conn.getresponse()
            data = res.read()
            self.assertEqual(status, res.status, data[:256])
            self.assertEqual("no-store", res.headers["Cache-Control"])
            self.assertIsNone(res.headers.get("Access-Control-Allow-Origin"))
            if res.headers.get_content_type() == "text/html":
                return data
            result = json.loads(data)
            if status != 200:
                self.assertEqual({"error"}, set(result))
            return result
        finally:
            conn.close()

    def test_storage_survives_restart_and_ui_update(self):
        with self.running():
            self.assertEqual("127.0.0.1", self.app.server_address[0])
            self.assertEqual(self.index.read_bytes(), self.request(path="/"))
            self.assertEqual([], self.request())
            payload = {"values": {"name": "회계팀 '<검토>'", "ready": False, "amount": 2.5, "note": None}}
            first = self.request("POST", body=payload)
            self.assertEqual(payload["values"], first["values"])
            second = self.request("POST", body=payload)
            self.assertNotEqual(first["id"], second["id"])
            route = "/api/records/" + first["id"]
            changed = self.request("PUT", route, {"values": {"name": "완료"}})
            self.assertEqual({"id": first["id"], "values": {"name": "완료"}}, changed)
        self.index.write_text("<p>수정본</p>", encoding="utf-8")
        with self.running():
            self.assertEqual(self.index.read_bytes(), self.request(path="/"))
            self.assertEqual([changed, second], self.request())
            self.request("DELETE", route)
            self.request("DELETE", route, status=404)
            self.request("PUT", route, payload, status=404)
            self.assertEqual([second], self.request())

    def test_only_same_origin_writes_no_other_files(self):
        with self.running():
            for name in ("/.data/records.sqlite3", "/index.html", "/../local_server.py", "/api/records?all=1"):
                self.request(path=name, status=404)
            for h in ({"Host": "not-local.invalid"}, {"Origin": "null"},
                      {"Origin": "https://other.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
                self.request(status=403, headers=h)
            for origin in (None, "null", "http://127.0.0.1:1"):
                headers = {"Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = origin
                self.request("POST", body={"values": {}}, status=403, headers=headers)
            self.request("POST", body={"values": {}}, status=415,
                         headers={"Origin": self.app.origin, "Content-Type": "text/plain"})
            self.assertEqual([], self.request())

    def test_malformed_writes_do_not_change_data_or_echo_fields(self):
        with self.running():
            for data in ([], {}, {"values": [1, 2]}, {"values": {"a": ["secret-value"]}},
                         {"values": {"n": float("nan")}}, {"values": {"__proto__": True}}):
                failed = self.request("POST", body=data, status=400)
                self.assertNotIn("secret-value", failed["error"])
            self.request("POST", headers={"Origin": self.app.origin, "Content-Type": "application/json",
                                          "Content-Length": str(server.MAX_BODY + 1)}, status=413)
            self.assertEqual([], self.request())

    def test_multiselect_roundtrip_only_for_registered_visible_options(self):
        fields = [dict(id="group", type="select", options=["참가", "불참"]),
                  dict(id="types", type="multiselect", options=["기초", "실습", "심화"], required=True,
                       showIf={"field": "group", "equals": "참가"}),
                  dict(id="requests", type="multiselect", options=["다음 달", "다음 주"])]
        config = json.dumps({"fields": fields}, ensure_ascii=False)
        self.index.write_text("<script>\nconst CONFIG = " + config + ";\n</script>", encoding="utf-8")
        with self.running():
            values = {"group": "참가", "types": ["기초", "실습"], "requests": []}
            item = self.request("POST", body={"values": values})
            self.assertEqual(values, item["values"])
            route = "/api/records/" + item["id"]
            for wrong in ([], "기초", ["기초", "기초"], ["등록 외"], [["기초"]], [1], [{}]):
                with self.subTest(wrong=wrong):
                    self.request("PUT", route, {"values": dict(values, types=wrong)}, status=400)
            for invalid in (dict(values, group="불참"), dict(values, other=["기초"]),
                            dict(values, requests=""), {"group": "참가", "requests": []}):
                self.request("POST", body={"values": invalid}, status=400)
            self.assertEqual([item], self.request())
            hidden = {"group": "불참", "requests": ["다음 주"]}
            self.request("PUT", route, {"values": hidden})
        with self.running():
            self.assertEqual([dict(item, values=hidden)], self.request())


if __name__ == "__main__":
    unittest.main()
