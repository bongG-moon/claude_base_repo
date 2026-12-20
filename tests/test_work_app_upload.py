"""Read the maker's browser-generated ZIP independently with Python's ZIP reader."""
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from zipfile import ZIP_STORED, ZipFile


SOURCE = Path(__file__).resolve().parents[1] / "scripts/work_app_standalone/upload.js"


@unittest.skipUnless(shutil.which("node"), "Run node to exercise the offline ZIP generator")
class QuickUploadTests(unittest.TestCase):
    def run_js(self, script):
        source = SOURCE.read_text(encoding="utf-8") + "\nconst assert = require('node:assert/strict');\n"
        return subprocess.run(["node", "-"], input=(source + script).encode("utf-8"),
                              check=True, stdout=subprocess.PIPE).stdout

    def test_two_utf8_files_and_crc(self):
        raw = self.run_js("""
const page = '<title>../../문서.html</title>' + '긴 한글 질문 📝'.repeat(40000);
const rules = {login_required:true, allowed_users:['01234'], allowed_teams:['AI/Data Platform', 'AI/Data Platform'],
               allowed_departments:['제조 기술']};
const blob = quickUploadZip(page, rules);
assert(blob instanceof Blob);
assert.equal(blob.type, 'application/zip');
blob.arrayBuffer().then(buffer => process.stdout.write(Buffer.from(buffer)));
""")
        with ZipFile(BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), ["index.html", "quick-access.json"])
            self.assertTrue(all(entry.compress_type == ZIP_STORED for entry in z.infolist()))
            self.assertEqual(z.read("index.html").decode("utf-8"),
                             "<title>../../문서.html</title>" + "긴 한글 질문 📝" * 40000)
            self.assertEqual(json.loads(z.read("quick-access.json")), {
                "login_required": True, "allowed_users": ["01234"], "allowed_teams": ["AI/Data Platform"],
                "allowed_departments": ["제조 기술"]})

    def test_invalid_access_cannot_become_login_only(self):
        self.run_js(r"""
for (const rules of [null, [], {}, {login_required:'true'}, {login_required:false}, {login_required:1},
                     Object.create({login_required:true}), {login_required:true, '../index.html':['A']},
                     {login_required:true, allowed_team:['A']}, JSON.parse('{"login_required":true,"__proto__":1}')]) {
  assert.throws(() => quickUploadZip('test', rules));
}
for (const list of [[], null, 7, '팀', [''], [null], [34], [' 팀'], ['A', 'B '], ['*'], ['A?'],
                    ['<EMP_NO>'], ['X\nY'], Array(1), ['가'.repeat(101)]]) {
  assert.throws(() => quickUploadZip('test', {login_required:true, allowed_teams:list}));
}
for (const page of [null, {}, '', '  ']) assert.throws(() => quickUploadZip(page, {login_required:true}));
for (const fake of ['Bearer EXAMPLE','password=example','postgresql://example','api_key: example']) {
  assert.throws(() => quickUploadZip(fake, {login_required:true}), /인증 정보/);
  assert.throws(() => quickUploadZip('test', {login_required:true, allowed_users:[fake]}), /인증 정보/);
}
""")

    def test_limits_are_on_uncompressed_utf8_bytes(self):
        self.run_js("""
const login = {login_required:true};
const overhead = new TextEncoder().encode(JSON.stringify(login, null, 2)).length;
const page = '한'.repeat(3000000) + 'x'.repeat(1000000 - overhead);
assert(quickUploadZip(page, login).size > 10000000); // ZIP headers are not part of the app.
assert.throws(() => quickUploadZip(page + 'x', login), /10MB/);
assert.throws(() => quickUploadZip('한'.repeat(10000000), login), /30MB/);
""")


if __name__ == "__main__":
    unittest.main()
