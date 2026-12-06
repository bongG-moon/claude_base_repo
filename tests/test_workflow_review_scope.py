import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import subprocess
import tempfile
import types
import unittest
import uuid
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / "standalone-skills/workflow-review/scripts/review.py"
spec = importlib.util.spec_from_file_location("workflow_review_scope", CLI)
reviewer = importlib.util.module_from_spec(spec)
# Observe only safe event IDs admitted by the scope reader; the actual patterns
# module is tested separately and in the installed-package smoke check.
probe = types.SimpleNamespace(
    analyze=lambda rows, label: [row.get("uuid", "boundary") for row in rows],
    summarize=lambda sets, installed: {"selected": sets, "installed": list(installed)},
)
with patch.dict(sys.modules, {"patterns": probe}):
    spec.loader.exec_module(reviewer)


class ScopeTests(unittest.TestCase):
    def setUp(self):
        # Keep the nested sanitized project key below legacy Windows path limits.
        tmp = tempfile.TemporaryDirectory(prefix="w", dir=CLI.parents[3])
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "c"
        self.project = Path(tmp.name) / "한글 업무-project"
        self.project.mkdir()
        self.store = self.config / "projects" / reviewer.project_key(self.project)
        self.store.mkdir(parents=True)
        self.sid = str(uuid.uuid4())

    def row(self, label, sid=None, days=0, cwd=None):
        return {
            "type": "user", "uuid": label, "sessionId": sid or self.sid,
            "cwd": str(self.project if cwd is None else cwd),
            "timestamp": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),
            "message": {"role": "user", "content": "sensitive content"},
        }

    def save(self, rows, sid=None):
        path = self.store / ((sid or self.sid) + ".jsonl")
        path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
        return path

    def audit(self, scope="session", sid=None):
        return reviewer.review(scope, self.project, sid or self.sid, 7, self.config)

    def test_current_session_does_not_scan_newer_siblings(self):
        sid2 = str(uuid.uuid4())
        self.save([self.row("old", days=100), self.row("new"),
                   {**self.row("child"), "isSidechain": True},
                   {**self.row("meta"), "isMeta": True}])
        self.save([self.row("other", sid2)], sid2)
        with patch.object(reviewer, "project_files", side_effect=AssertionError):
            data = self.audit()
        self.assertEqual(data["selected"], [["old", "new"]])
        self.assertEqual(data["status"], "success")
        for bad in ("", "../other", "${CLAUDE_SESSION_ID}"):
            result = reviewer.review("session", self.project, bad, 7, self.config)
            self.assertEqual(result["reason"], "current_session_id_required")
        self.assertEqual(self.audit(sid=str(uuid.uuid4()))["status"], "needs_input")

    def test_explicit_baseline_cli_direct_observations_and_not_claiming_savings(self):
        baseline = str(uuid.uuid4())
        skill = self.config / "skills" / "example-skill"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("private body")
        for sid, count in [(baseline, 13500), (self.sid, 300)]:
            rows = [self.row("q", sid)]
            rows.append({**self.row("body", sid), "isMeta": True,
                         "message": {"content": "Base directory for this skill: /x/.claude/skills/example-skill\nabc"}})
            rows.append({**self.row("a", sid), "type": "assistant", "message": {"id": "a", "usage": {"output_tokens": count},
                         "content": [{"type": "tool_use", "name": "Bash", "id": "run",
                                      "input": {"command": "python .claude/skills/example-skill/scripts/use.py"}}]}})
            rows.append({**self.row("r", sid), "message": {"content": [{"type": "tool_result", "tool_use_id": "run", "content": "x" * count}]}})
            self.save(rows, sid)
        def run(value):
            proc = subprocess.run([sys.executable, "-X", "utf8", "-B", str(CLI), "--project", str(self.project),
                                  "--session-id", self.sid, "--baseline-session", value],
                                  env=dict(os.environ, CLAUDE_CONFIG_DIR=str(self.config)), cwd=self.project,
                                  capture_output=True, check=True, encoding="utf8")
            self.assertNotRegex(proc.stdout, r"private|sensitive|xxxxx")
            return json.loads(proc.stdout)
        result = run(baseline)
        self.assertEqual("observed_only", result["comparison"]["status"])
        self.assertEqual({"output_tokens": -13200}, result["comparison"]["sessionTokenDelta"])
        self.assertEqual([{"skill": "example-skill", "delta": {"responseChars": -13200, "largeResponses": -1}}],
                         result["comparison"]["matched"])
        self.assertEqual(1, result["skillLoad"]["skills"][0]["materialReads"])
        self.assertEqual("unavailable", run(self.sid)["comparison"]["status"])
        self.assertEqual("unavailable", run("../invalid")["comparison"]["status"])
        self.save([self.row("a", baseline), self.row("b", baseline)], baseline)
        self.assertEqual("unavailable", run(baseline)["comparison"]["status"])

    def test_project_dates_per_message_and_scope_validation(self):
        self.save([self.row("before", days=20), self.row("inside")])
        foreign = str(uuid.uuid4())
        self.save([self.row("other", foreign, cwd=self.project.parent)], foreign)
        mismatch = str(uuid.uuid4())
        self.save([self.row("wrong id")], mismatch)
        self.assertEqual(self.audit("project")["selected"], [["inside"]])
        self.assertEqual(self.audit(sid=foreign)["status"], "needs_input")

    def test_unknown_timestamp_partial_and_no_disclosure(self):
        row = self.row("a")
        row.pop("timestamp")
        self.save([row])
        result = self.audit("project")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["coverage"]["records"], 0)
        self.assertEqual(result["limitations"], ["unknown_timestamp"])
        self.assertNotIn("sensitive", json.dumps(result))
        self.assertNotIn(str(self.project), json.dumps(result))

    def test_oversized_record_skipped_and_recovery_after_gap(self):
        long_row = self.row("oversized")
        long_row["message"]["content"] = "x" * 9000
        self.save([self.row("before"), long_row, self.row("after")])
        with patch.object(reviewer, "MAX_LINE_BYTES", 1024):
            data = self.audit()
        self.assertEqual(data["status"], "partial")
        self.assertEqual(data["selected"], [["before", "boundary", "after"]])
        self.assertIn("oversized_line", data["limitations"])

    def test_byte_budget_bounds_tail_and_prefers_recent_records(self):
        self.save([self.row(str(n)) for n in range(100)])
        with patch.object(reviewer, "MAX_FILE_BYTES", 4096), patch.object(
            reviewer, "MAX_BYTES", 3000
        ):
            result = self.audit()
        self.assertEqual(result["status"], "partial")
        self.assertLessEqual(result["coverage"]["bytesRead"], 3000)
        self.assertIn("99", result["selected"][0])
        self.assertNotIn("0", result["selected"][0])

    def test_project_scans_only_direct_session_files_and_skill_manifests(self):
        self.save([self.row("a")])
        child = self.store / "subagents"
        child.mkdir()
        (child / (str(uuid.uuid4()) + ".jsonl")).write_text("broken")
        for name in ("valid-skill", "empty", "invalid!"):
            folder = self.project / ".claude" / "skills" / name
            folder.mkdir(parents=True)
            if name != "empty":
                (folder / "SKILL.md").write_text("private body", encoding="utf-8")
        result = self.audit("project")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["installed"], ["valid-skill"])
        self.assertEqual(result["selected"], [["a"]])

    def test_reject_linked_transcript(self):
        target = self.config / "foreign.jsonl"
        target.write_text(json.dumps(self.row("foreign")))
        try:
            os.symlink(target, self.store / (self.sid + ".jsonl"))
        except OSError:
            self.skipTest("Symlink creation unavailable")
        self.assertEqual(self.audit()["coverage"]["records"], 0)

    def test_long_key_rejects_ambiguous_runtime_hashes(self):
        project = self.project / ("x" * 150) / ("y" * 50)
        key = reviewer.project_key(project)
        config = reviewer.io_path(self.config)
        stores = config / "projects"
        first = stores / (key[:200] + "-abcdef")
        first.mkdir()
        self.addCleanup(first.rmdir)
        self.assertEqual(reviewer.project_folder(config, project), first)
        second = stores / (key[:200] + "-123")
        second.mkdir()
        self.addCleanup(second.rmdir)
        with self.assertRaises(ValueError):
            reviewer.project_folder(config, project)

    def test_only_cited_evidence_session_metadata_is_returned(self):
        self.save([self.row("a")])
        sid2 = str(uuid.uuid4())
        self.save([self.row("b", sid2)], sid2)
        with patch.object(reviewer, "summarize", return_value={"findings": [{"evidence": ["S1/T1"]}]}):
            result = self.audit("project")
        self.assertEqual(set(result["evidenceSessions"]), {"S1"})
        source = result["evidenceSessions"]["S1"]
        self.assertIn(source["sessionPrefix"], [self.sid[:8], sid2[:8]])
        self.assertEqual(source["lastRecordDateUtc"], datetime.now(timezone.utc).date().isoformat())


if __name__ == "__main__":
    unittest.main()
