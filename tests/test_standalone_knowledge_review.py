import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / "standalone-skills/work-context-catalog/scripts/review_notes.py"
spec = importlib.util.spec_from_file_location("review_notes", CLI)
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)


class KnowledgeReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "테스트 지식" / "knowledge"
        self.root.mkdir(parents=True)

    def test_select_candidates_does_not_publish_or_write_other_notes(self):
        path = self.root.parent / "개인화후보.json"
        sample = dict(id="M01", text="결론 먼저", kind="personal-memory", status="inactive",
                      projects=["P01"], evidence=["S02:L3"])
        rows = [sample, dict(sample, id="M02", text="비공개"),
                dict(sample, id="K01", text="수율", kind="personal-knowledge", status="draft")]
        path.write_text(json.dumps(dict(version=1, review_required=True, partial=True,
                                        candidates=rows, session_ids={"S02": "비공개"})), encoding="utf8")
        before = path.read_bytes()
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(CLI), "--candidates",
                                 str(path), "--id", "K01", "M01"], cwd=self.root.parent,
                                encoding="utf-8", capture_output=True, timeout=10, check=True)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "review_required")
        self.assertFalse(data["saved"])
        self.assertTrue(data["partial"])
        self.assertEqual([c["id"] for c in data["candidates"]], ["K01", "M01"])
        self.assertNotIn("비공개", json.dumps(data, ensure_ascii=False))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [])
        for ids in ([], ["K02"], ["M01", "M01"], ["K01", "K02"]):
            with self.assertRaises(ValueError):
                notes.selected_candidates(path, ids)
        for invalid in ([dict(sample, status="active")], [sample, sample], [dict(sample, evidence=["../x"])]):
            path.write_text(json.dumps(dict(version=1, review_required=True, candidates=invalid)), encoding="utf8")
            with self.assertRaises(ValueError):
                notes.selected_candidates(path, ["M01"])

    def put(self, name, fields="", scope="project", status="active"):
        f = self.root / (name + ".md")
        f.write_text(f"---\ntitle: 비공개 제목\nscope: {scope}\nstatus: {status}\n"
                     f"updated: 2001-01-01\n{fields}\n---\n본문에 있는 비공개 자료\n",
                     encoding="utf-8-sig")
        return f

    def call(self, *args, expected=0):
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(CLI), "--root",
                                 str(self.root), "--scope", "project", *args],
                                cwd=self.root.parent, encoding="utf-8", capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn("비공개", result.stdout)
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)

    def test_changed_source_marks_dependents_and_stops_at_cycles(self):
        self.put("수율", "source_id: 기준\nsource_version: v3\ndepends_on: [보고서]")
        self.put("계산식", "depends_on: [수율]")
        self.put("보고서", "depends_on: [계산식, 수율]")
        self.put("다른지식", "source_id: 다른기준\nsource_version: v2")
        before = {f: f.read_bytes() for f in self.root.iterdir()}
        result = self.call("--source", "기준", "v4")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["sourceMatches"], 1)
        self.assertEqual(result["candidateCount"], 3)
        self.assertEqual([x["note"] for x in result["candidates"]], ["수율", "계산식", "보고서"])
        self.assertEqual(result["candidates"][1]["via"], "수율")
        self.assertEqual(self.call("--source", "기준", "v3")["candidates"], [])
        self.assertEqual({f: f.read_bytes() for f in self.root.iterdir()}, before)

    def test_only_explicit_review_date_and_active_scope(self):
        due = "review_on: 2001-01-01"
        self.put("개인", due, scope="personal")
        self.put("초안", due, status="draft")
        self.put("폐기", due, status="deprecated")
        self.put("검토", due)
        self.put("이전양식")
        self.put("다음해", "review_on: 2999-12-31")
        self.put("검토연결", "depends_on: [검토]")
        result = self.call()
        self.assertEqual(result["active"], 4)
        self.assertEqual(result["excluded"], 3)
        self.assertEqual([x["note"] for x in result["candidates"]], ["검토"])
        personal = notes.review(self.root, "personal")
        self.assertEqual([x["note"] for x in personal["candidates"]], ["개인"])

    def test_unconfirmed_version_is_not_a_change(self):
        self.put("출처", "source_id: standard")
        self.put("연관", "depends_on: [출처]")
        result = self.call("--source", "standard", "v2")
        self.assertEqual(result["candidates"], [{"note": "출처", "reason": "기준 버전 미확인"}])
        self.assertEqual(self.call("--source", "other", "v2")["sourceMatches"], 0)

    def test_invalid_or_unavailable_links_are_incomplete(self):
        self.put("유실", "depends_on: [알수없음]")
        self.put("잘못된날짜", "review_on: 2026-02-30")
        self.put("중복", "scope: personal")
        self.put("경로", "depends_on: [../outside]")
        self.put("대형", "title: " + "x" * 4100)
        (self.root / "sub").mkdir()
        result = self.call()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["skipped"], 5)
        self.assertEqual(result["unresolvedLinks"], 1)
        self.assertEqual(result["active"], 1)

    def test_limit_and_bounded_reply(self):
        for n in range(10):
            self.put("등록" + str(n), "review_on: 2005-01-01")
        with patch.object(notes, "MAX_ENTRIES", 7):
            result = notes.review(self.root, "project")
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["limitReached"])
        self.assertEqual(result["candidateCount"], 7)
        self.assertEqual(len(result["candidates"]), 5)

    def test_linked_note_not_opened(self):
        source = self.put("원본", "review_on: 2005-01-01").rename(self.root.parent / "outside.md")
        try:
            os.link(source, self.root / "복사.md")
        except PermissionError:
            self.skipTest("The current process cannot create hard links")
        with patch.object(notes, "header", side_effect=AssertionError("linked file opened")):
            self.assertEqual(notes.review(self.root, "project")["skipped"], 1)

    def test_windows_reparse_points_are_rejected_before_scanning(self):
        with patch.object(Path, "lstat") as metadata, patch.object(os, "scandir") as scan:
            metadata.return_value.st_mode = notes.stat.S_IFDIR
            metadata.return_value.st_file_attributes = 0x400
            with self.assertRaisesRegex(ValueError, "linked_path"):
                notes.review(self.root, "project")
            scan.assert_not_called()

    def test_missing_folder_does_not_create_or_scan_other_folders(self):
        self.root = self.root / "missing"
        self.assertEqual(self.call(expected=1)["status"], "failed")
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
