import json
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

HERE = Path(__file__).resolve().parents[1] / "standalone-skills" / "work-app"
sys.path.insert(0, str(HERE / "scripts"))
try:
    import quick_guide
    import work_app
finally:
    sys.path.pop(0)


class Page(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.sources = []
        self.feed(raw.decode())

    def handle_starttag(self, tag, attrs):
        if tag == "script" and "src" in dict(attrs):
            self.sources.append(dict(attrs)["src"])


class WorkAppTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        self.job = self.base / "설문.json"
        self.app = self.base / "내 작업"
        self.output = self.app / "QUICK_배포"

    def cli(self, *args):
        with patch.object(sys, "argv", ["work_app.py", *map(str, args)]):
            return work_app.main()

    def build(self, **extra):
        job = {"name": "test-app", "kind": "survey", "title": "의견", "storage": "browser", **extra}
        self.job.write_text(json.dumps(job), encoding="utf-8")
        return self.cli("build", self.job, "--out", self.app)

    def share(self, *args):
        return self.cli("share", self.app, *args)

    def team(self, *args):
        return self.share("--target", "quick-db", "--team", "팀 가", "--records", "exclude", "--shared-edit", *args)

    def test_missing_choice_does_not_publish(self):
        self.assertEqual(self.build(storage=None)["status"], "needs_input")
        self.assertFalse(self.app.exists())
        self.build()
        for opts in [(), ("--target", "static", "--days", 3, "--access", "login"),
                     ("--target", "quick-db", "--team", "팀", "--days", 1, "--records", "exclude"),
                     ("--target", "static", "--days", 1, "--records", "exclude")]:
            info = self.share(*opts)
            self.assertEqual(info["status"], "needs_input")
            self.assertTrue(info["questions"])
        self.assertFalse(self.output.exists())

    def test_local_korean_font_in_page_only_and_default_size_tier(self):
        for kind in work_app.PRESETS:
            cfg = work_app.configuration({"name": "local", "title": "간단한 업무", "kind": kind})
            css, js = work_app.builtin_view(kind)
            self.assertNotIn("base64,", css)
            raw = work_app.render(cfg, "browser", css, js)
            self.assertIn(b"font-src data:;", raw)
            self.assertEqual(raw.count(b"data:font/woff2;base64,"), 1)
            self.assertIn(b"SIL OPEN FONT LICENSE", raw)
            self.assertLess(len(raw), 1_000_000)
            legacy = work_app.render(cfg, "browser", "body{}", js)
            self.assertNotIn(b"font-src", legacy)
            self.assertNotIn(b"data:font", legacy)

    def test_local_survives_and_handoff_is_an_allowlist(self):
        self.build(storage="sqlite", kind="tasks", days=90)
        (self.app / ".data").mkdir()
        (self.app / ".data" / "records.sqlite3").write_bytes(b"private")
        (self.app / ".env").write_bytes(b"mysecret")
        page = (self.app / "index.html").read_bytes()
        self.assertFalse(Page(page).sources)
        self.assertTrue((self.app / "start.cmd").is_file())
        self.assertEqual(self.team()["status"], "review_required")
        self.assertFalse(self.output.exists())
        result = self.team("--db-days", 14)
        self.assertEqual(result["status"], "handoff_ready")
        self.assertFalse(result["deployed"])
        self.assertEqual(result["estimatedFileDays"], 365)
        self.assertEqual(result["maxDbDays"], 28)
        self.assertEqual(result["requestedDbDays"], 14)
        with ZipFile(result["path"]) as z:
            self.assertEqual(set(z.namelist()), {"index.html", "quick-access.json"})
            self.assertEqual(result["appBytes"], sum(n.file_size for n in z.infolist()))
            self.assertEqual(result["zipBytes"], Path(result["path"]).stat().st_size)
            self.assertEqual(json.loads(z.read("quick-access.json")),
                             {"login_required": True, "allowed_teams": ["팀 가"]})
            raw = z.read("index.html")
            self.assertEqual(Page(raw).sources, ["/reserved/quick.js"])
            self.assertNotIn(b"mysecret", raw)
            self.assertNotIn(b"/api/records", raw)
            self.assertNotIn(b"indexedDB", raw)
            self.assertEqual(raw, (self.output / "upload" / "index.html").read_bytes())
        self.assertEqual(page, (self.app / "index.html").read_bytes())
        with self.assertRaises(ValueError):
            self.team("--db-days", 14)

    def test_limits(self):
        for size, days in [(999_999, 365), (1_000_000, 365), (1_000_001, 28),
                           (10_000_000, 28), (10_000_001, 7)]:
            self.assertEqual(quick_guide.retention(size), days)
        self.build(days=28)
        for args in [("--db-bytes", 10_000_001), ("--used-bytes", 30_000_000), ("--days", 29)]:
            self.assertEqual(self.team(*args)["status"], "review_required")
            self.assertFalse(self.output.exists())
        self.assertEqual(self.team("--db-bytes", 10_000_000)["status"], "handoff_ready")

    def test_large_custom_view_uses_uncompressed_size(self):
        self.build(storage="memory")
        local = self.app / ".work"
        with (local / "ui.css").open("a") as f:
            f.write(" " * 1_001_000)
        self.app = self.base / "modified"
        self.cli("build", self.job, "--out", self.app, "--view", local)
        opts = ("--target", "static", "--records", "separate", "--access", "login", "--days", 90)
        self.assertEqual(self.share(*opts)["status"], "needs_input")
        result = self.share(*opts, "--reviewed-ui")
        self.assertEqual(result["status"], "review_required")
        self.assertGreater(result["appBytes"], 1_000_000)
        self.assertLess(result["zipBytes"], 1_000_000)
        self.assertEqual(result["estimatedFileDays"], 28)
        self.assertFalse((self.app / "QUICK_배포").exists())

    def test_static_explicit_public(self):
        self.build(title="</title><script>unsafe()</script>", days=365)
        result = self.share("--target", "static", "--access", "public", "--records", "separate")
        with ZipFile(result["path"]) as z:
            self.assertEqual(z.namelist(), ["index.html"])
            raw = z.read("index.html")
            self.assertNotIn(b"<script>unsafe()", raw)
            self.assertNotIn(b"indexedDB", raw)
            self.assertFalse(Page(raw).sources)
        self.assertIn("별도 검토", Path(result["handoff"]).read_text(encoding="utf-8"))

    def test_fail_closed_access_and_secrets(self):
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            self.build(days=7, description="Bearer mockCredentialForTests")
        self.assertFalse(self.app.exists())
        self.build(days=7)
        with self.assertRaises(ValueError):
            self.team("--access", "login")
        with self.assertRaises(ValueError):
            self.team("--user", "  ")
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            self.team("--team", "Bearer mockCredentialForTests")
        self.assertFalse(self.output.exists())

    def test_private_records_or_missing_backend(self):
        self.build(privateRows=True)
        self.assertEqual(self.team("--days", 2)["status"], "review_required")
        for target in ["mongodb", "postgresql", "api"]:
            self.assertEqual(self.share("--target", target)["status"], "needs_integration")
        self.assertFalse(self.output.exists())

    def test_later_privacy_request_does_not_prompt_for_shared_edit(self):
        self.build(days=14)
        result = self.share("--target", "quick-db", "--private-rows")
        self.assertEqual(result["status"], "review_required")
        self.assertFalse(result["questions"])
        self.assertIn("비공개", result["reasons"][0])
        self.assertFalse(self.output.exists())

    def test_changed_source_blocks_share_and_existing_output_kept(self):
        self.build()
        (self.app / "index.html").write_bytes(b"hand-edited")
        with self.assertRaises(ValueError):
            self.team("--days", 2)
        with self.assertRaises(ValueError):
            self.build()
        self.assertEqual((self.app / "index.html").read_bytes(), b"hand-edited")

    def test_no_unrecognized_data_or_bad_branch(self):
        for job in (dict(records=[1]), dict(name="../demo"), dict(fields=[{"id": "x", "label": "X", "type": "text",
                     "showIf": {"field": "missing", "equals": "bad"}}])):
            with self.assertRaises(ValueError):
                self.build(**job)
        self.assertFalse(self.app.exists())
