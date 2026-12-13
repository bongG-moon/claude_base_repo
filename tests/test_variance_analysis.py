import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "standalone-skills/variance-analysis/scripts/variance.py"
SUM = ["--group", "제품", "--value", "생산"]
RATE = ["--group", "제품", "--numerator", "양품", "--denominator", "검사"]


class VarianceAnalysis(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.a = self.base / "기준.csv"
        self.b = self.base / "현재.csv"
        self.a.write_text("제품,생산,양품,검사\nA,10,80,100\nB,20,10,10\n", "utf-8-sig")
        self.b.write_text("제품,생산,양품,검사\nA,12,40,50\nB,19,60,60\n", "cp949")

    def compare(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT),
                                 self.a.name, self.b.name, *args], cwd=self.base, text=True,
                                capture_output=True, timeout=15, encoding="utf-8")
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr + result.stdout[:200])
        self.assertNotIn("Traceback", result.stderr)
        row = json.loads(result.stdout)
        self.assertIs(row["complete"], ok)
        return row

    def test_sum_decimals_repeat_keys_and_new_removed(self):
        self.a.write_text('제품,생산\n01,"1,000.2"\n01,0.7\n1,8\n', "utf-8")
        self.b.write_text("생산,제품\n1000.1,01\n-3.25,X\n", "utf-8")
        before = hashlib.sha256(self.a.read_bytes()).hexdigest()
        info = self.compare(*SUM)
        self.assertEqual(info["delta"], "-12.05")
        self.assertEqual(info["group_counts"], {"common": 1, "new": 1, "removed": 1})
        self.assertEqual(info["top"][0]["key"], ["1"])
        self.assertEqual(info["top"][2]["contribution"], "-0.8")
        self.assertEqual(hashlib.sha256(self.a.read_bytes()).hexdigest(), before)
        self.assertTrue(Path(info["groups_csv"]).is_relative_to(self.base / "variance-analysis/outputs"))
        self.assertTrue(Path(info["summary_json"]).exists())

    def test_weighted_yield_changes_by_composition_only(self):
        info = self.compare(*RATE)
        self.assertEqual(info["base"], "81.8181818182")
        self.assertEqual(info["delta"], "9.0909090909")
        self.assertEqual(info["delta_unit"], "%p")
        self.assertEqual(info["contribution_total"], info["delta"])
        self.assertTrue(info["verified"])
        self.assertTrue(all(Decimal(r["within_pp"]) == 0 and r["mix_pp"] == r["contribution"]
                            for r in info["top"]))

    def test_new_rate_not_inferred_from_absence(self):
        self.a.write_text("제품,양품,검사\nA,9,10\nC,10,10\n", "utf-8")
        self.b.write_text("제품,양품,검사\nA,8,10\nD,7,10\n", "utf-8")
        info = self.compare(*RATE)
        rows = {r["key"][0]: r for r in info["top"]}
        self.assertEqual(rows["A"]["within_pp"], "-5")
        self.assertEqual(rows["A"]["mix_pp"], "0")
        self.assertIsNone(rows["C"]["current"])
        self.assertIsNone(rows["D"]["base"])
        self.assertIsNone(rows["D"]["within_pp"])
        self.assertEqual(info["contribution_total"], "-20")

    def test_repeated_group_top_is_limited_and_export_is_safe(self):
        data = "제품,구역,생산\n" + "".join(f"=1+2,{i},100\n" for i in range(250))
        self.a.write_text(data, "utf-8")
        self.b.write_text(data.replace(",100\n", ",200\n"), "utf-8")
        info = self.compare(*SUM, "--group", "구역")
        self.assertEqual((len(info["top"]), info["omitted_groups"]), (5, 245))
        self.assertLess(len(json.dumps(info)), 4000)
        with Path(info["groups_csv"]).open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 250)
        self.assertEqual(rows[0]["group_제품"], "'=1+2")

    def test_overwrite_and_wrong_headers(self):
        info = self.compare(*SUM, "--output", "결과")
        proof = Path(info["groups_csv"]).read_bytes()
        self.compare(*SUM, "--output", "결과", ok=False)
        self.assertEqual(proof, Path(info["groups_csv"]).read_bytes())
        self.b.write_text("제품,생산,생산\nA,1,2\n", "utf-8")
        self.assertIn("중복", self.compare(*SUM, ok=False)["error"])

    def test_malformed_inputs_have_position_no_raw_value_and_no_partial_output(self):
        for row in ["A,0,0", "A,10,3", "A,-1,3", "A,NaN,2", "A,1,Infinity", "A,SECRET_VALUE,2",
                    "A,,3", ",1,2", "A,1,2,3"]:
            with self.subTest(row=row):
                self.b.write_text("제품,양품,검사\n" + row + "\n", "utf-8")
                message = self.compare(*RATE, ok=False)["error"]
                self.assertIn("비교 2행", message)
                self.assertNotIn("SECRET_VALUE", message)
        self.assertFalse((self.base / "variance-analysis").exists())

    def test_empty_period_is_not_zero(self):
        self.b.write_text("제품,생산\n", "utf-8")
        self.assertIn("데이터가 없습니다", self.compare(*SUM, ok=False)["error"])

    @unittest.skipUnless(importlib.util.find_spec("openpyxl"), "XLSX requires openpyxl")
    def test_xlsx_requires_explicit_sheet_and_rejects_formulas(self):
        from openpyxl import Workbook
        self.a = self.base / "대상.xlsx"
        book = Workbook()
        sheet = book.create_sheet("계획")
        sheet.append(["제품", "생산", "기타"])
        sheet.append(["A", 11, "=1+2"])
        sheet.append(["B", 20])
        book.save(self.a)
        self.assertIn("--sheet", self.compare(*SUM, ok=False)["error"])
        info = self.compare(*SUM, "--sheet", "계획")
        self.assertEqual(info["delta"], "0")
        sheet["B2"] = "=3+4"
        book.save(self.a)
        self.assertIn("수식", self.compare(*SUM, "--sheet", "계획", ok=False)["error"])


if __name__ == "__main__":
    unittest.main()
