"""Exercise the same report commands and formats exposed by each independent ZIP."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1] / "standalone-skills"


def script(name):
    return ROOT / ("report-" + name) / "scripts" / (name + ".py")


class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def put(self, name, data):
        dest = self.root / name
        dest.write_text(data, encoding="utf8", newline="")
        return dest

    def invoke(self, name, *args, code=0):
        out = subprocess.run([sys.executable, "-X", "utf8", "-B", str(script(name)), *map(str, args)],
                             text=True, capture_output=True, timeout=15, encoding="utf8", cwd=self.root)
        self.assertEqual(code, out.returncode, (out.stdout, out.stderr))
        self.assertEqual("", out.stderr)
        return json.loads(out.stdout)

    def test_shared_parser_kept_identical(self):
        self.assertEqual(script("refresh").with_name("report_text.py").read_bytes(),
                         script("audit").with_name("report_text.py").read_bytes())

    def test_html_end_to_end_preserves_script_css_attribute_and_source(self):
        text = '<!doctype html>\r\n<style>/* 출고량 80개 */</style><p title="출고량 80개">출고량 80개</p><script>let a="출고량 80개"</script>'
        html = self.put("가상.html", text)
        change = self.put("changes.csv", "before,after\n출고량 80개,출고량 100개\n")
        result = self.invoke("refresh", html, "--changes", change, "--output", "new/새.html")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["replacements"], 1)
        self.assertEqual(Path(result["outputPath"]).read_bytes(),
                         text.replace('>출고량 80개<', '>출고량 100개<').encode())
        self.assertEqual(html.read_bytes(), text.encode())
        src = self.put("truth.csv", "metric,value,unit\n출고량,100,개\n")
        result = self.invoke("audit", result["outputPath"], "--source", src)
        self.assertEqual(result["counts"], {"pass": 1})
        self.assertEqual(self.invoke("audit", html, "--source", src)["status"], "mismatch")
        self.invoke("refresh", html, "--changes", change, "--output", html, code=2)
        self.assertEqual(html.read_bytes(), text.encode())

    def test_directed_replacements_and_escaping(self):
        h = self.put("a.html", "<p>1 &amp; 2</p><p>1 &amp; 2</p>")
        inventory = self.invoke("refresh", h)
        self.assertEqual(inventory["locations"], 2)
        self.assertEqual(inventory["preview"][0]["text"], "1 & 2")
        changes = self.put("map.json", '[{"before":"1 & 2","after":"<img> & 3","id":2}]')
        d = self.invoke("refresh", h, "--changes", changes)
        self.assertEqual(Path(d["outputPath"]).read_text("utf8"), "<p>1 &amp; 2</p><p>&lt;img&gt; &amp; 3</p>")

    def test_reusable_map_and_simultaneous_substitution(self):
        t = self.put("base.txt", "예상 {{출고량}}\n기준 80\n참고 180,080")
        changes = self.put("map.csv", "before,metric\n{{출고량}},총계\n80,기준\n")
        src = self.put("current.csv", "metric,value\n총계,80\n기준,90\n")
        d = self.invoke("refresh", t, "--changes", changes, "--values", src)
        self.assertEqual(Path(d["outputPath"]).read_text("utf8"), "예상 80\n기준 90\n참고 180,080")

    def test_invalid_maps_do_not_publish(self):
        f = self.put("old.md", "# 현황\n80\n80\n100개\n")
        for row in ("80,90", "출고,입고", "100,90\n100개,90개", "100,100", "10,1", "1,1,1"):
            source = self.put("change.csv", "before,after\n" + row)
            result = self.invoke("refresh", f, "--changes", source, code=2)
            self.assertEqual(result["status"], "failed")
            self.assertFalse((self.root / "report-refresh/outputs").exists())

    def test_office_xml_preserves_all_other_parts(self):
        for ext, location, ns in [("docx", "word/document.xml", "wordprocessingml"),
                                  ("pptx", "ppt/slides/slide1.xml", "drawingml")]:
            xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<q:p xmlns:q="http://schemas.openxmlformats.org/{ns}/2006/main">'
                   '<q:r><q:t>출고량 </q:t><q:t>80개</q:t></q:r></q:p>')
            self.source = self.root / ("가상." + ext)
            with zipfile.ZipFile(self.source, "w") as z:
                z.writestr(location, xml)
                z.writestr("media/other.bin", b"\x00\x01\xff")
            before = hashlib.sha256(self.source.read_bytes()).digest()
            ch = self.put("map.csv", "before,after\n80개,120개\n")
            revised = self.invoke("refresh", self.source, "--changes", ch)
            with zipfile.ZipFile(revised["outputPath"]) as z:
                self.assertEqual(z.read(location).decode(), xml.replace("80개", "120개"))
                self.assertEqual(z.read("media/other.bin"), b"\x00\x01\xff")
            src = self.put("src.csv", "metric,value,unit\n출고량,120,개\n")
            self.assertEqual(self.invoke("audit", revised["outputPath"], "--source", src)["status"], "success")
            self.assertEqual(before, hashlib.sha256(self.source.read_bytes()).digest())

    def test_not_a_zip_and_protected_files(self):
        for file in ["보안.docx", "보안.pptx"]:
            src = self.put(file, "<DOCUMENT SAFER DEMO>")
            self.invoke("refresh", src, code=2)
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("ppt/slides/slide1.xml", "<!DOCTYPE foo><foo/>")
        self.invoke("refresh", src, code=2)

    def test_arithmetic_html_table_and_korean(self):
        f = self.put("r.html", "<table><tr><td>A구역</td><td>40</td><td>개</td></tr>"
                     "<tr><td>B구역</td><td>60개</td></tr></table><p>합계 100개</p>"
                     "<p>합계 증가율 25%</p><p>수율은 95.2%입니다.</p><p>수율 증감 0.4%p</p>")
        src = self.put("truth.csv", "metric,value,unit,components,previous,mode,change,change_metric,tolerance\n"
                       "A구역,40,개,,,,,,\nB구역,60,개,,,,,,\n합계,100,개,A구역|B구역,80,pct,25,합계 증가율,0\n"
                       "수율,95.2,%,,94.8,pp,0.4,수율 증감,0.01\n")
        result = self.invoke("audit", f, "--source", src)
        self.assertEqual(result["counts"], {"pass": 9}, result)
        self.assertEqual(result["status"], "success")

    def test_ambiguous_issues_missing_or_units(self):
        f = self.put("r.md", "수율 91%p\n생산량 100\n생산량 101개\n생산량 100개")
        src = self.put("a.csv", "metric,value,unit\n수율,91,%\n생산량,100,개\n손실,1,개")
        r = self.invoke("audit", f, "--source", src)
        self.assertEqual(r["status"], "mismatch")
        self.assertFalse(r["complete"])
        self.assertEqual(r["counts"], {"mismatch": 2, "pass": 1, "unverified": 2})

    def test_bad_sums_deltas_and_zero_denominator(self):
        f = self.put("r.txt", "A 40개\nB 60개\n합산 99개")
        src = self.put("a.csv", "metric,value,unit,components,previous,mode,change\n"
                       "A,40,개,,0,pct,0\nB,60,개,,50,delta,5\n합산,99,개,A|B,,,")
        result = self.invoke("audit", f, "--source", src)
        self.assertEqual(result["counts"], {"pass": 3, "unverified": 1, "mismatch": 2}, result)

    def test_summary_bounded_immutable(self):
        txt = self.put("r.txt", "수율 30%\n"*100)
        ref = self.put("data.csv", "metric,value,unit\n수율,99,%")
        item = self.invoke("audit", txt, "--source", ref, "--output", "checks/a.json")
        self.assertEqual(len(item["issues"]), 5)
        self.assertEqual(item["otherIssues"], 46)
        self.invoke("audit", txt, "--source", ref, "--output", "checks/a.json", code=2)
        for val in ["NaN", "1e100", "inf", "900원"]:
            invalid = self.put("bad.csv", "metric,value,unit\n수율," + val + ",%")
            self.invoke("audit", txt, "--source", invalid, code=2)
