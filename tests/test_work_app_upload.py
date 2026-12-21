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
                    ['<EMP_NO>'], ['X\nY'], Array(1), ['가'.repeat(101)], ['개인 테스트'], ['테스트용'],
                    ['가상 조직','개인_테스트용'], ['로그인한 사용자 전체'], ['팀명'], ['A,B'], ['---']]) {
  assert.throws(() => quickUploadZip('test', {login_required:true, allowed_teams:list}));
}
for (const value of ['이름','테스트용','본인','A B','EMP_NO','000123,001234']) {
  assert.throws(() => quickUploadZip('test', {login_required:true, allowed_users:[value]}));
}
assert.deepEqual(quickAccess({login_required:true, allowed_users:['U006','000123']}).allowed_users,['U006','000123']);
for (const page of [null, {}, '', '  ']) assert.throws(() => quickUploadZip(page, {login_required:true}));
for (const fake of ['Bearer EXAMPLE','password=example','postgresql://example','api_key: example',
                   'accessKey=EXAMPLE','secretKey=EXAMPLE','access_key_id=EXAMPLE','secret_access_key=EXAMPLE']) {
  assert.throws(() => quickUploadZip(fake, {login_required:true}), /인증 정보/);
  assert.throws(() => quickUploadZip('test', {login_required:true, allowed_users:[fake]}), /인증 정보/);
}
const nested = JSON.stringify({hosttype:'lake',accessKey:'EXAMPLE',secretKey:'EXAMPLE'});
assert.throws(() => checkCredentials(JSON.parse(nested)), /인증 정보/);
assert.throws(() => checkCredentials({fields:[{options:['A',nested]}]}), /인증 정보/);
assert.throws(() => quickUploadZip(JSON.stringify({description:nested}), {login_required:true}), /인증 정보/);
""")

    def test_readback_rejects_corruption_wrong_scope_or_unexpected_entries(self):
        self.run_js("""
(async()=>{
  const rule={login_required:true};
  const bytes = new Uint8Array(await quickUploadZip('test',rule).arrayBuffer());
  verifyQuickZip(bytes,rule);
  assert.throws(()=>verifyQuickZip(bytes,{...rule,allowed_users:['000123']}));
  const restricted={...rule,allowed_teams:['설비 기술']};
  const other = new Uint8Array(await quickUploadZip('test',restricted).arrayBuffer());
  assert.throws(()=>verifyQuickZip(other,rule));
  const start=new DataView(bytes.buffer).getUint32(bytes.length-6,true);
  assert.throws(()=>verifyQuickZip(bytes.slice(0,-2),rule));
  for (const pos of [14,30,30+'index.html'.length,start+16,start+46,bytes.length-12]) {
    const bad=bytes.slice();
    bad[pos]^=1;
    assert.throws(()=>verifyQuickZip(bad,rule));
  }
  const duplicate=bytes.slice(), recordSize=46+'index.html'.length;
  duplicate.set(bytes.subarray(start,start+recordSize),start+recordSize);
  assert.throws(()=>verifyQuickZip(duplicate,rule));
})().catch(error=>{console.error(error);process.exitCode=1;});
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
