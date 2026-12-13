"""개별 ZIP의 원본을 하네스가 없는 임시 폴더에서 실행하는 회귀 시험."""
from __future__ import annotations

import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(path):
    spec = importlib.util.spec_from_file_location("portable_" + path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


class PortableBusinessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)

    def copy_skill(self, name):
        target = self.work / name
        shutil.copytree(ROOT / "standalone-skills" / name, target)
        return target

    def run_script(self, script, *args, ok=True):
        env = {k: v for k, v in os.environ.items() if "COMPANY" not in k.upper() and k != "PYTHONPATH"}
        result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", str(script), *map(str, args)],
                                cwd=self.work, env=env, text=True, encoding="utf-8", capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_native_skill_create_isolated_and_existing_source_preserved(self):
        skill = self.copy_skill("asset-factory")
        body = self.work / "body.md"; body.write_text("# 주간 조회\n실제 도구로 필요한 값만 조회합니다.", encoding="utf-8")
        destination = self.work / "weekly-summary"
        args = ("--destination", destination, "--name", "weekly-summary", "--description", "주간 조회", "--body", body)
        result = self.run_script(skill / "scripts/author_skill.py", *args)
        self.assertEqual(Path(result["path"]), destination / "SKILL.md")
        original = (destination / "SKILL.md").read_bytes()
        self.run_script(skill / "scripts/author_skill.py", *args, ok=False)
        self.assertEqual((destination / "SKILL.md").read_bytes(), original)
        self.assertFalse((self.work / ".claude/settings.json").exists())

    def test_skill_bad_name_does_not_create(self):
        skill = self.copy_skill("asset-factory")
        body = self.work / "body.md"; body.write_text("업무", encoding="utf-8")
        self.run_script(skill / "scripts/author_skill.py", "--destination", self.work / "bad", "--name", "../bad", "--description", "설명", "--body", body, ok=False)
        self.assertFalse((self.work / "bad").exists())

    def test_new_project_does_not_need_separate_skill_folder_preparation(self):
        script = self.copy_skill("asset-factory") / "scripts/author_skill.py"
        dst = self.work / ".claude" / "skills" / "weekly-report"
        body = self.work / "body.md"
        body.write_text("업무를 요약합니다.", encoding="utf-8")
        args = ["--name", "weekly-report", "--description", "주간 보고", "--body", body]
        self.run_script(script, "--destination", dst, *args)
        self.assertTrue((dst / "SKILL.md").is_file())
        missing = self.work / "missing"
        self.run_script(script, "--destination", missing / ".claude/skills/weekly-report", *args, ok=False)
        self.assertFalse(missing.exists())

    def test_standard_mcp_starter_is_self_contained_and_not_registered(self):
        skill = self.copy_skill("asset-factory")
        destination = self.work / "my-tools"
        result = self.run_script(skill / "scripts/create_project.py", "--destination", destination)
        self.assertFalse(result["registered"])
        self.assertFalse(result["platformVerified"])
        self.assertIn("def register_tools", (destination / "src/mcp/tools.py").read_text(encoding="utf-8"))
        self.assertTrue((destination / "local_server.py").is_file())
        self.assertTrue((destination / "test_tools.py").is_file())
        self.assertFalse((self.work / ".mcp.json").exists())
        self.run_script(skill / "scripts/create_project.py", "--destination", destination, ok=False)

    def test_standard_mcp_template_source_hashes_and_local_copies_match(self):
        skill = ROOT / "standalone-skills/asset-factory"
        sources = json.loads((skill / "assets/template-source.json").read_text(encoding="utf-8-sig"))
        for row in sources:
            source = ROOT / row["path"]
            relative = row["path"].split("assets/template/", 1)[1]
            copied = skill / "assets/template" / relative
            self.assertEqual(row["normalization"], "utf8-lf")
            # Git/Windows 줄바꿈 차이만 정규화한다. 공백과 코드 내용은 그대로 검사한다.
            original = source.read_text(encoding="utf-8").encode("utf-8")
            bundled = copied.read_text(encoding="utf-8").encode("utf-8")
            self.assertEqual(hashlib.sha256(original).hexdigest(), row["sha256"], row["path"])
            self.assertEqual(bundled, original, relative)

    def test_organize_real_move_and_undo_isolated(self):
        skill = self.copy_skill("file-organizer")
        script = skill / "scripts/organize.py"
        files = self.work / "자료"; files.mkdir()
        (files / "보고서.txt").write_text("원본", encoding="utf-8")
        (files / "수치.csv").write_text("열\n1", encoding="utf-8")
        (files / "실행.exe").write_bytes(b"keep")
        (files / "기존폴더").mkdir()
        plan, receipt, undo = (self.work / n for n in ("plan.json", "receipt.json", "undo.json"))
        planned = self.run_script(script, "plan", "--folder", files, "--output", plan)
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(len(planned["moves"]), 2)
        self.assertTrue((files / "보고서.txt").exists())
        result = self.run_script(script, "apply", "--plan", plan, "--receipt", receipt)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(len(result["moves"]), 2)
        self.assertEqual((files / "문서/보고서.txt").read_text(encoding="utf-8"), "원본")
        self.assertFalse((files / "보고서.txt").exists())
        self.run_script(script, "undo", "--receipt", receipt, "--output", undo)
        self.assertEqual((files / "보고서.txt").read_text(encoding="utf-8"), "원본")
        self.assertEqual((files / "실행.exe").read_bytes(), b"keep")

    def test_invalid_later_move_fails_before_any_file_moves(self):
        skill = self.copy_skill("file-organizer")
        script = skill / "scripts/organize.py"
        folder = self.work / "inputs"
        folder.mkdir()
        for i in range(9):
            (folder / f"{i}.txt").write_text("a")
        plan = self.work / "new" / "nested" / "plan.json"
        response = self.run_script(script, "plan", "--folder", folder, "--output", plan)
        self.assertEqual((response["movesCount"], len(response["moves"])), (9, 5))
        self.assertNotIn("sha256", response["moves"][0])
        data = json.loads(plan.read_text(encoding="utf-8"))
        del data["moves"][-1]["size"]
        plan.write_text(json.dumps(data), encoding="utf-8")
        failed = self.run_script(script, "apply", "--plan", plan, ok=False)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(len(list(folder.glob("*.txt"))), 9)
        self.assertFalse((folder / "문서").exists())

    def test_self_time_surfaces_inner_loop_hidden_by_cumulative_callers(self):
        script = self.copy_skill("fast-anything") / "scripts/profile_python.py"
        target = self.work / "example.py"
        target.write_text("def inner():\n n=0\n for i in range(500000): n+=i\n return n\n"
                          + "\n".join(f"def call{i}(): return " + (f"call{i-1}()" if i else "inner()")
                                      for i in range(10)) + "\ncall9()", encoding="utf-8")
        result = self.run_script(script, "--diagnostics", target)
        self.assertEqual(result["top_self"]["name"], "inner")
        self.assertEqual(len(result["project_functions"]), 5)

    def test_profile_diagnostic_does_not_print_target_data(self):
        script = self.copy_skill("fast-anything") / "scripts/profile_python.py"
        target = self.work / "example.py"
        target.write_text("raise ValueError('private-fixture')", encoding="utf-8")
        plain = self.run_script(script, target, ok=False)
        detail = self.run_script(script, "--diagnostics", target, ok=False)
        self.assertNotIn("diagnostic", plain)
        self.assertEqual(detail["diagnostic"], {"error_type": "ValueError", "target_line": 1})
        self.assertNotIn("private-fixture", str(detail))

    def test_organize_changed_file_does_not_move(self):
        skill = self.copy_skill("file-organizer"); mod = module(skill / "scripts/organize.py")
        folder = self.work / "files"; folder.mkdir(); source = folder / "a.txt"; source.write_text("before")
        plan = mod.plan(folder); source.write_text("after")
        result = mod.execute(plan, self.work / "receipt.json")
        self.assertTrue(result["failures"]); self.assertTrue(source.exists()); self.assertFalse((folder / "문서/a.txt").exists())

    def test_organize_destination_race_and_path_traversal(self):
        skill = self.copy_skill("file-organizer"); mod = module(skill / "scripts/organize.py")
        folder = self.work / "files"; folder.mkdir(); source = folder / "a.txt"; source.write_text("original")
        plan = mod.plan(folder); (folder / "문서").mkdir(); (folder / "문서/a.txt").write_text("existing")
        result = mod.execute(plan, self.work / "receipt.json")
        self.assertTrue(result["failures"])
        self.assertEqual((folder / "문서/a.txt").read_text(), "existing")
        self.assertEqual(source.read_text(), "original")
        plan["moves"][0]["name"] = "../a.txt"
        with self.assertRaises(ValueError): mod.execute(plan, self.work / "bad.json")
        self.assertFalse((self.work / "bad.json").exists())

    def test_organize_undo_preserves_new_original_and_changed_moved_file(self):
        skill = self.copy_skill("file-organizer"); mod = module(skill / "scripts/organize.py")
        folder = self.work / "files"; folder.mkdir(); source = folder / "a.txt"; source.write_text("original")
        receipt = mod.execute(mod.plan(folder), self.work / "receipt.json")
        source.write_text("new file at original path")
        result = mod.execute(receipt, self.work / "undo-conflict.json", undo=True)
        self.assertTrue(result["failures"])
        self.assertEqual(source.read_text(), "new file at original path")
        self.assertEqual((folder / "문서/a.txt").read_text(), "original")
        source.unlink()
        (folder / "문서/a.txt").write_text("edited moved file")
        result = mod.execute(receipt, self.work / "undo-changed.json", undo=True)
        self.assertTrue(result["failures"]); self.assertFalse(source.exists())
        self.assertEqual((folder / "문서/a.txt").read_text(), "edited moved file")




    def test_portable_entries_do_not_call_company_runtime(self):
        for name in ("asset-factory", "file-organizer"):
            for path in (ROOT / "standalone-skills" / name).rglob("*"):
                if path.suffix not in (".py", ".md"): continue
                text = path.read_text(encoding="utf-8-sig")
                for token in ("company_agent_runtime", "import company_agent", "--state-root", "company-agent:medium-worker"):
                    self.assertNotIn(token, text, str(path))


if __name__ == "__main__":
    unittest.main()
