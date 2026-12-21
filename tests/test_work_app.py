import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from io import BytesIO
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
        survey = json.loads(self.job.read_text(encoding="utf-8"))["kind"] == "survey"
        return self.share("--target", "quick-db", "--team", "팀 가", "--owner-included", "--records", "exclude",
                          "--ack-db-scope" if survey else "--shared-edit", *args)

    def test_no_implicit_survey_or_public_privacy_waiver(self):
        self.build()
        self.assertEqual(self.share("--team", "A", "--shared-edit")["status"], "needs_input")
        with self.assertRaises(ValueError):
            self.share("--team", "A?", "--ack-db-scope")
        for flag in ("--sensitive", "--private-rows"):
            info = self.share("--target", "static", "--access", "public", flag)
            self.assertEqual(info["status"], "review_required")
        self.assertFalse(self.output.exists())

    def test_missing_choice_does_not_publish(self):
        pending = self.build(storage=None)
        self.assertEqual(pending["status"], "needs_input")
        self.assertEqual(pending["target"], "quick-db")
        self.assertEqual(len(pending["questions"]), 2)
        self.assertIn("소유자", pending["questions"][1])
        self.assertFalse(self.app.exists())
        self.build()
        for opts in [(), ("--target", "static", "--days", 3, "--access", "restricted"),
                     ("--target", "quick-db", "--team", "팀", "--days", 1, "--records", "exclude"),
                     ("--target", "static", "--days", 1, "--records", "exclude")]:
            info = self.share(*opts)
            self.assertEqual(info["status"], "needs_input")
            self.assertTrue(info["questions"])
        self.assertFalse(self.output.exists())

    def test_direct_quick_defaults_and_owner_setup(self):
        self.job.write_text(json.dumps(dict(name="feedback", title="의견", kind="survey")), encoding="utf-8")
        args = ("build", self.job, "--team", "팀 가", "--owner-included", "--out", self.app)
        pending = self.cli(*args)
        self.assertEqual(len(pending["questions"]), 1)
        self.assertFalse(self.app.exists())
        result = self.cli(*args, "--ack-db-scope")
        self.assertEqual(result["status"], "handoff_ready")
        self.assertEqual((result["target"], result["records"]), ("quick-db", "exclude"))
        self.assertEqual((result["requestedDays"], result["requestedDbDays"]), (28, 28))
        self.assertFalse(result["serverEnforcedPrivacy"])
        self.assertFalse(result["deployed"])
        self.assertEqual(Path(result["ownerFile"]).read_text(encoding="utf-8"), "work-app-owner-v1")
        self.assertIn("work-app-owner.txt", Path(result["handoff"]).read_text(encoding="utf-8"))
        self.assertIn("소유자", Path(result["guide"]).read_text(encoding="utf-8"))
        with ZipFile(result["path"]) as z:
            self.assertEqual(set(z.namelist()), {"index.html", "quick-access.json"})
            self.assertEqual(json.loads(z.read("quick-access.json")),
                             {"login_required": True, "allowed_teams": ["팀 가"]})
            raw = z.read("index.html")
            self.assertIn(work_app.QUICK_BOOTSTRAP.encode(), raw)
            self.assertIn(b'"storage": "quick-db"', raw)
            self.assertFalse(Page(raw).sources)
            self.assertNotIn(b"indexedDB", raw)

    def test_all_services_default_to_quick_and_never_assume_edit_access(self):
        for kind in ("tasks", "checklist", "collection"):
            with self.subTest(kind=kind):
                job = dict(name="service", title="업무", kind=kind)
                self.job.write_text(json.dumps(job), encoding="utf-8")
                args = ("build", self.job, "--access", "login", "--out", self.base / kind)
                pending = self.cli(*args, "--ack-db-scope")
                self.assertEqual(pending["status"], "needs_input")
                self.assertEqual(pending["target"], "quick-db")
                self.assertEqual(len(pending["questions"]), 1)
                result = self.cli(*args, "--shared-edit")
                self.assertEqual(result["status"], "handoff_ready")
                self.assertNotIn("ownerFile", result)
                with ZipFile(result["path"]) as z:
                    self.assertEqual(json.loads(z.read("quick-access.json")), {"login_required": True})

    def test_private_direct_build_cannot_silently_downgrade(self):
        self.assertEqual(self.build(storage="quick-db", privateRows=True)["status"], "review_required")
        self.job.write_text(json.dumps(dict(name="feedback", title="의견", kind="survey")), encoding="utf-8")
        base = ("build", self.job, "--ack-db-scope", "--out", self.app)
        for opts in [("--access", "public"), ("--sensitive",), ("--private-rows",),
                     ("--days", "29"), ("--db-bytes", "10000001")]:
            with self.subTest(opts=opts):
                result = self.cli(*base, *opts)
                self.assertEqual(result["status"], "review_required")
                self.assertEqual(result["questions"], [])
                self.assertFalse(self.app.exists())
        self.assertEqual(self.cli(*base, "--access", "restricted")["status"], "needs_input")
        self.build()
        self.assertEqual(self.share("--team", "팀 가", "--owner-included", "--ack-db-scope")["target"], "quick-db")

    def test_legacy_or_custom_survey_needs_explicit_builtin_view(self):
        self.build()
        view = self.app / ".work"
        (view / "ui.js").write_text("alert('legacy');", encoding="utf-8")
        legacy = self.base / "legacy"
        self.cli("build", self.job, "--view", view, "--out", legacy)
        original = (legacy / "index.html").read_bytes()
        opts = ("share", legacy, "--ack-db-scope", "--user", "U006", "--owner-included", "--reviewed-ui")
        result = self.cli(*opts)
        self.assertEqual(result["status"], "review_required")
        self.assertIn("--use-builtin-ui", result["reasons"][0])
        self.assertFalse((legacy / "QUICK_배포").exists())
        result = self.cli(*opts, "--use-builtin-ui")
        self.assertEqual(result["status"], "handoff_ready")
        with ZipFile(result["path"]) as z:
            self.assertNotIn(b"alert('legacy');", z.read("index.html"))
        self.assertEqual((legacy / "index.html").read_bytes(), original)

    @unittest.skipUnless(shutil.which("node"), "Requires node for a simulated SDK bootstrap")
    def test_quick_sdk_bootstrap_only_on_exact_origin(self):
        mock = r"""
const assert = require('node:assert/strict'), vm = require('node:vm');
const bootstrap = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
for (const url of ['file:///index.html','http://localhost/app/', 'https://quick.skhynix.com.example.org/',
                   'https://quick.skhynix.com:9000/app/', 'https://quick.skhynix.com/app/', 'http://quick.skhynix.com/app/']) {
  const location = new URL(url);
  let node, started = 0;
  const root = {setAttribute(){}, removeAttribute(){}};
  const context = {location,runQuickApp(){started++}, document:{getElementById:()=>root,
    createElement:()=>({}),head:{append(el){node=el}}}};
  vm.runInNewContext(bootstrap,context);
  assert.equal(started,0);
  if (location.host !== 'quick.skhynix.com') { assert.equal(node,undefined); continue; }
  assert.equal(node.src,'/reserved/quick.js');
  node.onload(); assert.equal(started,0);
  context.quick={db:{collection(){}}};node.onload();assert.equal(started,1);
}
"""
        subprocess.run(["node", "-e", mock], input=json.dumps(work_app.QUICK_BOOTSTRAP).encode(), check=True)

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
            self.assertFalse(Page(raw).sources)
            self.assertIn(work_app.QUICK_BOOTSTRAP.encode(), raw)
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

    def test_restricted_access_needs_real_identifiers_and_owner_confirmation(self):
        self.build(kind="collection")
        for flag, value in (("--team", "테스트용"), ("--team", "개인 테스트"), ("--department", "개인_테스트용"),
                            ("--department", "테스트 용도"), ("--team", "팀명"), ("--team", "로그인 사용자 전체"),
                            ("--team", "TEST"), ("--team", "공정팀,품질팀"), ("--user", "자신"), ("--user", "EMP_NO")):
            with self.subTest(flag=flag, value=value):
                info = self.share("--access", "restricted", "--shared-edit", "--owner-included",
                                  "--team", "품질팀", flag, value)
                self.assertEqual(info["status"], "needs_input")
                self.assertIn("실제 사번", info["questions"][0])
                self.assertFalse(self.output.exists())
        args = ("--access", "restricted", "--shared-edit", "--team", "AI/Data Platform",
                "--department", "가상 부서", "--user", "0004321", "--user", "U006", "--user", "U006")
        pending = self.share(*args)
        self.assertEqual(pending["status"], "needs_input")
        self.assertIn("소유자", pending["questions"][0])
        self.assertFalse(self.output.exists())
        info = self.share(*args, "--owner-included")
        self.assertEqual(info["status"], "handoff_ready")
        with ZipFile(info["path"]) as z:
            self.assertEqual(json.loads(z.read("quick-access.json")), {
                "login_required": True, "allowed_teams": ["AI/Data Platform"],
                "allowed_departments": ["가상 부서"], "allowed_users": ["0004321", "U006"]})

    def test_equipment_board_login_keeps_access_file_and_separates_credentials(self):
        self.job.write_text(json.dumps({"kind": "tasks", "name": "equipment", "title": "설비 이상 현황판"}),
                            encoding="utf-8")
        args = ("build", self.job, "--out", self.app, "--shared-edit")
        for opts in ((), ("--access", "login")):
            info = self.cli(*args, *opts, "--team", "테스트용")
            self.assertEqual(info["status"], "needs_input")
            self.assertFalse(self.app.exists())
        info = self.cli(*args, "--access", "login")
        self.assertFalse(info["deployed"])
        self.assertEqual(info["status"], "handoff_ready")
        with ZipFile(info["path"]) as z:
            self.assertEqual(sorted(z.namelist()), ["index.html", "quick-access.json"])
            self.assertIsNone(z.testzip())
            policy = json.loads(z.read("quick-access.json"))
            self.assertEqual(policy, {"login_required": True})
            self.assertIs(policy["login_required"], True)
        self.assertEqual([p.name for p in self.app.iterdir() if p.suffix in (".json", ".txt")], [])
        for path in (info["guide"], info["handoff"]):
            text = Path(path).read_text(encoding="utf-8")
            for word in ("로그인 사용자 전체", "삭제", "403", "조직명", "HTML만", "인증 JSON", "복원", "자동 보관"):
                self.assertIn(word, text)
            self.assertNotIn(quick_guide.OWNER_FILE, text)

    def test_zip_verification_fails_closed_on_mismatch(self):
        policy = {"login_required": True, "allowed_teams": ["품질팀"]}
        original = json.dumps(policy, ensure_ascii=False, indent=2).encode()
        def packed(raw=original, name="index.html", extra=None):
            buf = BytesIO()
            with ZipFile(buf, "w") as target:
                target.writestr(name, b"dummy index")
                if raw is not None:
                    target.writestr("quick-access.json", raw)
                if extra:
                    target.writestr(extra, b"only for tests")
            return buf.getvalue()
        good = packed()
        quick_guide.verify_archive(good, policy)
        with self.assertRaises(ValueError):
            quick_guide.verify_archive(packed(None), None)
        with self.assertWarns(UserWarning):
            duplicate = packed(extra="index.html")
        for raw in (duplicate, packed(None), packed(b"{"), packed(b'{"login_required":true}'),
                    packed(original.replace(b'true', b'1')), packed(original.replace(b'true', b'false')),
                    packed(original.replace(b'true', b'false, "login_required":true')),
                    packed(name="parent/index.html"), packed(extra="work-app-owner.txt"),
                    packed(extra="backup.json"), good.replace(b"dummy index", b"other index"), b"bad zip"):
            with self.assertRaises(ValueError):
                quick_guide.verify_archive(raw, policy)

    def test_raw_pasted_credentials_blocked_before_json_escaping(self):
        for key in ("accessKey", "secretKey", "access_key_id", "secretAccessKey", "api_key"):
            sample = json.dumps({key: "EXAMPLE_ONLY"})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "인증 정보") as rejected:
                self.build(description=sample)
            self.assertNotIn("EXAMPLE_ONLY", str(rejected.exception))
            self.assertFalse(self.app.exists())
        self.job.write_text(json.dumps({"kind":"survey","name":"feedback","title":"점검",
                                      "fields":[{"label":"보기","type":"select","id":"f1",
                                                 "options":[json.dumps({"accessKey":"EXAMPLE_ONLY"})]}]}),
                            encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "인증 정보"):
            self.cli("build", self.job, "--out", self.app, "--access", "login", "--ack-db-scope")
        self.assertFalse(self.app.exists())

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

    def test_multiselect_spec_in_survey_and_shared_page(self):
        field = dict(id="topics", label="선택 과목", type="multiselect", required=True,
                     options=["공정", "품질"])
        for options in ([], ["한 개"], ["A", "A"], ["A", " B"], ["A", {}], ["A", "B" * 121],
                        [str(i) for i in range(31)]):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "options"):
                self.build(fields=[dict(field, options=options)])
        for kind in ("tasks", "checklist", "collection"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "survey"):
                self.build(kind=kind, fields=[field])
        with self.assertRaisesRegex(ValueError, "showIf"):
            self.build(fields=[field, dict(id="why", label="이유", type="text",
                                           showIf=dict(field="topics", equals="공정"))])
        self.assertFalse(self.app.exists())
        fields = [dict(id="use", label="참여", type="checkbox"),
                  dict(field, showIf=dict(field="use", equals=True)),
                  dict(field, id="interests", required=False, options=[str(i) for i in range(30)])]
        self.build(fields=fields, storage="sqlite", days=7)
        self.assertIn("복수선택", (self.app / "사용가이드.html").read_text(encoding="utf-8"))
        upload = self.team()
        self.assertEqual(upload["status"], "handoff_ready")
        for page in (self.app / "index.html", self.output / "upload/index.html"):
            config = page.read_text(encoding="utf-8").split("const CONFIG = ", 1)[1].split(";\n", 1)[0]
            self.assertEqual(json.loads(config)["fields"], fields)
