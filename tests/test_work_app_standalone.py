"""End-to-end package checks for the offline Work App maker."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MAKER = ROOT / "scripts/work_app_standalone"
ASSETS = ROOT / "standalone-skills/work-app/assets"


class StandaloneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name) / "새 폴더/Work-App.html"
        cls.command = [sys.executable, "-X", "utf8", "-B", str(MAKER / "build.py"), "--out", str(cls.out)]
        subprocess.run(cls.command, check=True, cwd=tmp.name)
        cls.html = cls.out.read_text(encoding="utf-8")

    def test_exclusive_file_and_reproducibility(self):
        saved = self.out.read_bytes()
        result = subprocess.run(self.command, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(saved, self.out.read_bytes())
        self.assertNotIn(str(ROOT), self.html)
        self.assertEqual(self.html.count("data:font/woff2;base64,"), 1)
        self.assertIn("connect-src 'none'", self.html)
        self.assertNotIn("<script src=", self.html)
        self.assertLess(len(saved), 1_000_000)
        other = self.out.with_name("other.html")
        subprocess.run(self.command[:-1] + [str(other)], check=True)
        self.assertEqual(saved, other.read_bytes())

    def test_survey_editor_package(self):
        target = self.out.parent / "bundle" / "Work-App.html"
        cmd = self.command[:-1] + [str(target), "--zip"]
        subprocess.run(cmd, check=True)
        bundle = target.with_name("work-app-standalone.zip")
        with ZipFile(bundle) as z:
            self.assertEqual(z.namelist(), ["Work-App.html", "사용안내.txt"])
            self.assertEqual(z.read("Work-App.html"), self.out.read_bytes())
            self.assertIn("복수 선택", z.read("사용안내.txt").decode("utf-8-sig"))
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    @unittest.skipUnless(shutil.which("node"), "Run node to exercise the embedded JS generator")
    def test_all_downloads(self):
        def content(start, end):
            return self.html.split(start, 1)[1].split(end, 1)[0]
        payload = {
            "bundle": json.loads(content('<script id="data" type="application/json">', '</script>')),
            "font": content('<style id="typeface">', '</style>'),
            "attack": "</title></script><script>alert(1)</script>&한글 @@CONFIG@@ $&",
        }
        code = content('<script>', '</script>').rsplit('start();', 1)[0] + """
const {bundle, font, attack} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
for (const base of Object.values(bundle.configs)) {
  for (const storage of ['browser','memory','quick-db']) {
    const cfg = {...base, title:attack, description:attack, storage, accent:'#3457da'};
    cfg.fields[0].label = attack;
    const page = renderApp(bundle, font, cfg, false);
    new Function(page.split('<script>')[1].split('</script>')[0]);
    require('fs').writeFileSync(cfg.kind + '-' + storage + '.html', page);
  }
}
"""
        subprocess.run(["node", "-e", code], cwd=self.out.parent, check=True,
                       input=json.dumps(payload).encode())
        for kind in ("survey", "tasks", "checklist", "collection"):
            for storage in ("memory", "browser", "quick-db"):
                with self.subTest(kind=kind, storage=storage):
                    path = self.out.with_name(f"{kind}-{storage}.html")
                    page = path.read_text(encoding="utf-8")
                    self.assertLess(path.stat().st_size, 1_000_000)
                    self.assertEqual(page.count("</script>"), 1)
                    if storage == "quick-db":
                        self.assertIn("connect-src 'self'", page)
                        self.assertIn("/reserved/quick.js", page)
                    else:
                        self.assertIn("connect-src 'none'", page)
                        self.assertNotIn("/reserved/quick.js", page)
                    self.assertIn((ASSETS / f"store-{storage}.js").read_text(encoding="utf-8"), page)
                    self.assertIn((ASSETS / "fonts/Pretendard-OFL.txt").read_text(encoding="utf-8"), page)
                    cfg = json.loads(page.split("const CONFIG = ", 1)[1].split(";\n", 1)[0])
                    self.assertEqual(cfg["storage"], storage)
                    self.assertEqual(cfg["title"], payload["attack"])
                    self.assertEqual(cfg["fields"][0]["label"], payload["attack"])
                    if kind == "survey":
                        self.assertEqual(len(cfg["fields"][0]["options"]), 5)
                        self.assertEqual([f["type"] for f in cfg["fields"]], ["select", "multiselect", "textarea"])
                    if kind == "checklist":
                        self.assertEqual(cfg["fields"][-1]["showIf"]["equals"], "이상 있음")


if __name__ == "__main__":
    unittest.main()
