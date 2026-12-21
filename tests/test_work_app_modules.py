"""QUICK optional module contracts. No network calls or package installs."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parents[1] / "standalone-skills/work-app/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import work_app
    import quick_guide
    import quick_modules
finally:
    sys.path.pop(0)


class ModuleSelection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = self.root / "input.json"
        self.out = self.root / "result"
        self.info = dict(name="test-case", kind="tasks", title="작업")
        self.login = ["--access", "login", "--shared-edit"]
        self.restricted = ["--team", "점검팀", "--shared-edit", "--owner-included"]
        self.lake = ["--module", "lake", "--lake-table", "demo.records", "--lake-columns", "status,remarks"]
        self.s3 = ["--attachments", "--s3-origin", "https://storage.skhynix.com", "--s3-prefix", "demo/check",
                   "--s3-config", "inspection.json"]

    def build(self, *options):
        self.job.write_text(json.dumps(self.info), encoding="utf-8")
        with patch.object(sys, "argv", ["work_app.py", "build", str(self.job), "--out", str(self.out), *options]):
            return work_app.main()

    def test_verified_assets_only_and_retention(self):
        result = self.build(*self.login, "--module", "chart", "--module", "xlsx", "--module", "chart", *self.s3)
        self.assertEqual(result["status"], "handoff_ready")
        with ZipFile(result["path"]) as z:
            self.assertEqual(sorted(z.namelist()), ["index.html", "libs/chart.js", "libs/xlsx.js", "quick-access.json"])
            self.assertEqual(json.loads(z.read("quick-access.json")), {"login_required": True})
            self.assertEqual(sum(a.file_size for a in z.infolist()), result["appBytes"])
            self.assertEqual(result["estimatedFileDays"], 28)
            self.assertGreater(result["appBytes"], 1_000_000)
            page = z.read("index.html").decode()
            self.assertIn("connect-src 'self' https://storage.skhynix.com;", page)
            self.assertIn("script-src 'unsafe-inline' 'self';", page)
            self.assertNotIn('secretKey', page)
        template = json.loads((self.out/"inspection.example.json").read_text("utf-8"))
        self.assertEqual((template["accessKey"],template["secretKey"]), ("",""))
        self.assertFalse((self.out/"inspection.json").exists())

    def test_non_module_default_and_attachment_only(self):
        for args in ([], ["--attachments"]):
            self.out = self.root / ("files" if args else "basic")
            result = self.build(*self.login, *args)
            with ZipFile(result["path"]) as z:
                self.assertEqual(sorted(z.namelist()), ["index.html", "quick-access.json"])
                page = z.read("index.html").decode()
                self.assertNotIn("function installOptional(", page)
                self.assertEqual("function installAttachments(" in page, bool(args))
                self.assertIn("connect-src 'self';", page)
                self.assertNotIn("https://registry.npmjs.org", page)
            self.assertEqual(result["estimatedFileDays"],365)
            self.assertFalse(list(self.out.glob("*.example.json")))

    def test_invalid_modules_cannot_silently_publish(self):
        for opts in (self.lake, ["--s3-config","test.json"], self.s3[1:], self.s3[:-2],
                     ["--lake-table","schema.table"], ["--module","xlsx","--days","365"]):
            self.assertEqual(self.build(*self.login,*opts)["status"],"review_required")
        for index, values in [(2,["http://s.skhynix.com","https://s.skhynix.com/path","https://s.skhynix.com@external.invalid",
                                "https://s.skhynix.com.example.org","https://*.skhynix.com","https://a.skhynix.com;"]),
                              (4,["x/../a","%2e","/abc","abc//def","abc?token"]),
                              (6,["../demo.json","quick-access.json","secret.txt","lakehouse_config.json"])]:
            for value in values:
                opts = self.s3.copy()
                opts[index] = value
                self.assertEqual(self.build(*self.login,*opts)["status"], "review_required", value)
        self.info["kind"]="survey"
        for opts in (self.lake, ["--attachments"]):
            result=self.build("--user","00102","--owner-included","--ack-db-scope",*opts)
            self.assertEqual(result["status"],"review_required")
        self.info["kind"]="collection"
        self.assertEqual(self.build(*self.login,"--module","chart")["status"],"review_required")
        self.info["fields"]=[dict(id="attachments",type="text",label="첨부")]
        with self.assertRaisesRegex(ValueError,"예약"):
            self.build(*self.login)
        self.assertFalse(self.out.exists())

    def test_lake_only_with_real_allowlist_and_reviewed_sdk(self):
        self.assertEqual(self.build(*self.restricted[:-1],*self.lake)["status"],"needs_input")
        self.assertEqual(self.build("--team","테스트용","--owner-included","--shared-edit",*self.lake)["status"],"needs_input")
        for key, value in [(3,"demo.a;drop"),(3,"a"),(3,"a..b"),(5,"*"),(5,"a, A"),(5,"b AS c"),(5,"a,")]:
            options=self.lake.copy()
            options[key]=value
            self.assertEqual(self.build(*self.restricted,*options)["status"],"review_required")
        with patch.object(quick_modules,"libraries",side_effect=quick_modules.MissingSDK("검토 필요")):
            self.assertEqual(self.build(*self.restricted,*self.lake)["status"],"needs_integration")
        self.assertFalse(self.out.exists())
        _, forms = quick_modules.handoff({"modules":["lake"]})
        self.assertEqual(json.loads(forms["lakehouse_config.example.json"]),{"user_id":"","token":""})

    def test_hash_mismatch_and_credential_scan(self):
        manifest=json.loads((quick_modules.ROOT/"manifest.json").read_bytes())
        (self.root/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
        data=(quick_modules.ROOT/"xlsx.js").read_bytes()
        (self.root/"xlsx.js").write_bytes(data+b" ")
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            quick_modules.libraries(["xlsx"],self.root)
        quick_guide.scan(quick_modules.scannable("libs/xlsx.js",data))
        for name, raw in [("index.html",data),("libs/xlsx.js",data+b" "),("libs/xlsx.js",b"password = fake-only")]:
            with self.assertRaises(ValueError):
                quick_guide.scan(quick_modules.scannable(name,raw))

    def test_no_local_or_static_module_loading(self):
        self.info["storage"]="browser"
        with self.assertRaisesRegex(ValueError,"로컬"):
            self.build("--module","xlsx")
        self.build()
        with patch.object(sys,"argv",["work_app.py","share",str(self.out),"--target","static","--access","login",
                                      "--module","xlsx"]):
            self.assertEqual(work_app.main()["status"],"review_required")
        self.assertFalse((self.out/"QUICK_배포").exists())
