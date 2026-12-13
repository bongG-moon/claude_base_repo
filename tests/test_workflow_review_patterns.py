import importlib.util
import json
from pathlib import Path
import sys
import unittest


script = Path(__file__).resolve().parents[1] / "standalone-skills/workflow-review/scripts/patterns.py"
spec = importlib.util.spec_from_file_location("workflow_patterns_test_module", script)
patterns = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = patterns
spec.loader.exec_module(patterns)


class Conversation:
    def __init__(self, prefix):
        self.prefix = prefix
        self.rows = []
        self.request()

    def request(self):
        self.rows.append({"type": "user", "uuid": f"{self.prefix}-{len(self.rows)}",
                          "message": {"content": "민감한 주문 내용"}})

    def tool(self, name, args, result, error=False):
        cid = f"{self.prefix}:{len(self.rows)}"
        self.rows.append({"type": "assistant", "message": {"id": cid, "content": [
            {"type": "tool_use", "id": cid, "name": name, "input": args}]}})
        self.rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": cid, "is_error": error, "content": result}]}})

    def read(self, text, offset=1, path="민감한 고객 파일.csv"):
        self.tool("Read", {"file_path": path, "offset": offset}, text)


def report(*conversations, installed=()):
    return patterns.summarize([patterns.analyze(iter(c.rows), f"S{i}") for i, c in enumerate(conversations, 1)], installed)


class WorkflowPatternTests(unittest.TestCase):
    def test_real_cli_project_wrapper_and_slash_expansion(self):
        c = Conversation("cli")
        c.rows[0]["message"]["content"] = "<command-message>oracle-query</command-message>\n<command-name>/oracle-query</command-name>"
        run = 'python -X utf8 -B "C:/private project/.claude/skills/oracle-query/source/skills/oracle-query/scripts/query.py" execute --id 1'
        c.tool("Bash", {"command": 'cd "C:/private project" && ' + run}, '{"status":"query_selection_required","ok":false}', True)
        c.tool("Bash", {"command": "cd x && echo " + run}, "ok")
        c.tool("Bash", {"command": "cd x && " + run + " && echo ok"}, "ok")
        row, = report(c)["skillLoad"]["skills"]
        self.assertEqual((1, 1, 1, 0), (row["invocations"], row["runnerCalls"], row["waiting"], row["failures"]))
        self.assertNotIn("private project", str(report(c)))

    def test_peak_ignores_review_turn_and_duplicate_records(self):
        c = Conversation("peak")
        c.rows[0]["message"]["content"] = "/html-report private"
        c.read("private")
        c.rows.extend(c.rows[-2:])
        c.request()
        for _ in range(3):
            c.read("sample")
        c.request()
        for _ in range(4):
            c.read("private")
        c.tool("Skill", {"skill": "workflow-review"}, "ok")
        data = report(c, c)
        self.assertEqual({"toolCalls": 3, "evidence": ["S1/T2"]}, data["busiestTask"])
        self.assertEqual(1, data["skillLoad"]["skills"][0]["invocations"])
        self.assertNotIn("private", str(data))

    def test_skill_time_is_max_recorded_roundtrip_not_parallel_sum(self):
        c = Conversation("timing")
        for second, text in [(2, "ok"), (3, "ok"), (59, '{"status":"approval_required"}')]:
            c.tool("Skill", {"skill": "oracle-query"}, text)
            c.rows[-2]["timestamp"] = "2026-12-01T00:00:00Z"
            c.rows[-1]["timestamp"] = f"2026-12-01T00:00:{second:02}Z"
        c.tool("Skill", {"skill": "oracle-query"}, "missing time")
        item, = report(c)["skillLoad"]["skills"]
        self.assertEqual((2, 3000, "S1/T1"), (item["timedCalls"], item["maxRoundTripMs"], item["slowestEvidence"]))

    def test_skill_load_counts_attachment_and_direct_script_only(self):
        c = Conversation("secret")
        c.tool("Skill", {"skill": "oracle-query"}, "ok")
        root = "C:/private files/.claude/skills/oracle-query"
        body = "Base directory for this skill: " + root + "\n" + "비" * 14000
        c.rows.append({"type": "user", "uuid": "meta", "isMeta": True,
                       "message": {"content": [{"type": "text", "text": body}]}})
        script = f'python -X utf8 -B "{root}/source/skills/oracle-query/scripts/query.py" execute'
        c.tool("PowerShell", {"command": script}, "ab")
        c.tool("Bash", {"command": "echo " + script}, "x" * 13000)
        c.tool("Bash", {"command": "python other.py " + script}, "x" * 13000)
        c.tool("mcp__unrelated", {}, "x" * 15000)
        data = report(c, c)
        row, = data["skillLoad"]["skills"]
        self.assertEqual((1, 1, len(body), 4), (row["invocations"], row["runnerCalls"], row["materialChars"], row["responseChars"]))
        self.assertEqual("largeMaterials", data["experiment"]["signal"])
        self.assertEqual("untested", data["experiment"]["status"])
        self.assertNotRegex(json.dumps(data, ensure_ascii=False), r"private files|비비|secret|mcp__")

    def test_skill_trial_points_to_failure_and_skips_approval(self):
        c = Conversation("s")
        cmd = {"command": "python standalone-skills/presentation/scripts/slides.py"}
        for _ in range(2):
            c.tool("Bash", cmd, '{"status":"input_required"}', True)
            c.request()
        self.assertNotIn("experiment", report(c))
        for _ in range(2):
            c.tool("Bash", cmd, "failed", True)
        data = report(c)
        row, = data["skillLoad"]["skills"]
        self.assertEqual((2, 2, 1), (row["waiting"], row["failures"], row["repeatedFailures"]))
        self.assertEqual(["S1/T3"], data["experiment"]["evidence"])
        self.assertEqual("repeatedFailures", data["experiment"]["signal"])

    def test_skill_load_duplicate_read_and_separate_private_identifiers(self):
        c = Conversation("s")
        c.tool("Skill", {"skill": "private-unknown"}, "ok")
        for _ in range(2):
            c.read("internal", path=".claude/skills/week-plan/SKILL.md")
        data = report(c, installed=["week-plan"])
        self.assertEqual("week-plan", data["experiment"]["skill"])
        self.assertEqual("duplicateReads", data["experiment"]["signal"])
        self.assertEqual(2, len(data["skillLoad"]["skills"]))
        self.assertNotRegex(str(data), "private-unknown|internal")

    def test_skill_load_bounded_and_audit_ignored(self):
        c = Conversation("f")
        for i in range(16):
            c.tool("Skill", {"skill": "custom-" + str(i)}, "a" * i)
        c.request()
        c.tool("Skill", {"skill": "presentation"}, "x" * 20000)
        c.tool("Bash", {"command": 'python .claude/skills/workflow-review/scripts/review.py --project . --session-id x --baseline-session y'}, "receipt")
        data = report(c)
        self.assertEqual(4, data["skillLoad"]["omitted"])
        self.assertEqual(15, data["skillLoad"]["skills"][0]["responseChars"])
        self.assertNotIn("experiment", data)

    def test_duplicate_reads_require_same_content_range_and_task(self):
        c = Conversation("private-id")
        for content, offset in [("가", 1), ("나", 2), ("가", 1), ("다", 1)]:
            c.read(content, offset)
        c.tool("Edit", {"file_path": "민감한 고객 파일.csv"}, "ok")
        c.read("다")
        c.read("File unchanged since last read.")
        c.read("File unchanged since last read.")
        c.rows.append({"type": "system", "subtype": "compact_boundary"})
        c.read("다")
        c.request()
        c.read("다")
        findings = report(c, c)["findings"]  # forked transcript or multiple references
        self.assertEqual(1, len(findings))
        self.assertEqual(("duplicate_read", 1, 1), (findings[0]["kind"], findings[0]["count"], findings[0]["observedChars"]))
        self.assertNotIn("민감한", json.dumps(findings, ensure_ascii=False))
        self.assertNotIn("private-id", str(findings))

    def test_data_volume_measures_only_delivered_text_not_the_database_size(self):
        c = Conversation("private")
        chars = patterns.LARGE_TEXT + 6
        text = "핵" * chars
        c.read(text)
        c.read(text)
        c.tool("Bash", {"command": "python secret.py"}, [{"type": "text", "text": text}])
        c.tool("mcp__private__something", {}, text)
        c.tool("Read", {"file_path": "private.pdf"}, [{"type": "image", "data": text}])
        f = {f["kind"]: f for f in report(c)["findings"]}
        self.assertEqual((3, chars * 3), (f["large_data"]["count"], f["large_data"]["observedChars"]))
        self.assertEqual(1, f["duplicate_read"]["count"])
        self.assertEqual({"file": chars, "shell": chars, "mcp": chars}, f["large_data"]["charsBySource"])
        self.assertNotIn("핵", json.dumps(f, ensure_ascii=False))

    def test_same_failed_retry_is_scoped_and_redacted(self):
        c = Conversation("private")
        args = {"command": "python secret.py"}
        for _ in range(3):
            c.tool("PowerShell", args, "private error", True)
        c.tool("PowerShell", args, "other error", True)
        c.tool("PowerShell", {"command": "changed"}, "other error", True)
        c.request()
        c.tool("PowerShell", {"command": "changed"}, "other error", True)
        c.rows.append({"type": "system", "subtype": "compact_boundary"})
        c.tool("PowerShell", {"command": "changed"}, "other error", True)
        for _ in range(2):
            c.tool("Bash", args, '{"status":"large_query_approval_required"}', True)
        f = report(c, c)["findings"]
        self.assertEqual([("repeated_failure", 2)], [(x["kind"], x["count"]) for x in f])
        self.assertEqual({"shell": 26}, f[0]["charsBySource"])
        self.assertNotRegex(str(f), r"secret|private|other error")

    def test_structured_failures_exclude_parallel_calls_and_success(self):
        c = Conversation("mcp")
        for _ in range(2):
            c.tool("mcp__private__read", {"id": 1}, '{"status":"failed"}')
        self.assertEqual(1, report(c)["findings"][0]["count"])
        c.rows[2], c.rows[3] = c.rows[3], c.rows[2]
        self.assertEqual([], report(c)["findings"])
        c.rows[2], c.rows[3] = c.rows[3], c.rows[2]
        c.rows[2]["message"]["content"][0]["content"] = '{"status":"success"}'
        self.assertEqual([], report(c)["findings"])

    def test_recurring_output_verified_and_installed_match(self):
        def workflow(series):
            c = Conversation(series)
            c.tool("mcp__warehouse__query_dataset", {"dataset_key": "민감한 DB키"},
                   '{"complete":true,"row_count":50}')
            c.tool("Bash", {"command": "python 집계.py"}, "ok")
            c.tool("Write", {"file_path": "민감한 보고서.html", "content": "확정된 결과"}, "ok")
            c.read("     1\t확정된 결과", path="민감한 보고서.html")
            return c
        a, b, d, bad = (workflow(s) for s in "abcd")
        bad.tool("Bash", {"command": "python post.py"}, "error", True)
        self.assertEqual([], report(a, a, b, bad)["findings"])
        findings = report(a, a, b, d, bad, installed=["html-report", "private"])["findings"]
        self.assertEqual(1, len(findings))
        self.assertEqual("recurring_workflow", findings[0]["kind"])
        self.assertEqual(3, findings[0]["count"])
        self.assertEqual(["데이터 조회", "Python 처리", "HTML 생성"], findings[0]["steps"])
        self.assertEqual(["html-report"], findings[0]["installedSkills"])
        for secret in ("민감한", "확정된 결과", "집계.py", "warehouse"):
            self.assertNotIn(secret, json.dumps(findings, ensure_ascii=False))
        d.tool("Bash", {"command": "python more.py"}, "working")
        self.assertEqual([], report(a, b, d)["findings"])

    def test_generic_actions_and_unverified_creation_do_not_imply_reusable_success(self):
        jobs = []
        for s in range(3):
            c = Conversation(str(s))
            c.read("source", path="app.py")
            c.tool("Edit", {"file_path": "app.py"}, "ok")
            c.tool("Bash", {"command": "pytest"}, "1 passed")
            c.request()
            c.read("source")
            c.tool("Write", {"file_path": "report.html", "content": "saved"}, "ok")
            c.read("mismatch", path="report.html")
            jobs.append(c)
        self.assertEqual([], report(*jobs)["findings"])

    def test_own_skill_rolls_back_observations_and_usage_for_its_turn(self):
        c = Conversation("scope")
        c.read("real data")
        c.read("real data")
        c.request()
        c.read("audit detail")
        c.read("audit detail")
        c.tool("Skill", {"skill": "workflow-review"}, "ok")
        result = report(c)
        self.assertEqual(1, result["findings"][0]["count"])
        self.assertEqual(1, result["tasksReviewed"])
        self.assertEqual(2, result["usage"]["messagesWithMissingUsage"])

    def test_direct_installed_runner_also_excludes_only_its_own_turn(self):
        packaged = 'C:/한글 폴더/.claude/skills/workflow-review/source/skills/workflow-review/scripts/review.py'
        local = 'C:/hermes/standalone-skills/workflow-review/scripts/review.py'
        for command in (f'python -X utf8 -B "{packaged}" --project "." --scope project',
                        f'& "C:/Python/python.exe" "{local}" --project C:/work --session-id id'):
            c = Conversation("session")
            c.read("real")
            c.read("real")
            c.request()
            c.read("audit")
            c.read("audit")
            c.tool("PowerShell", {"command": command.replace("/", "\\")}, "receipt")
            result = report(c)
            self.assertEqual(1, result["tasksReviewed"])
            self.assertEqual(1, result["findings"][0]["count"])
            self.assertEqual(2, result["usage"]["messagesWithMissingUsage"])
        for command in ('python unrelated/review.py --project . --scope project',
                        f'echo python "{packaged}" --project . --scope project',
                        f'python -c "log" "{packaged}" --project . --scope project',
                        f'python "{packaged}" --user-file foo'):
            self.assertFalse(patterns.invokes_review(command))

    def test_usage_is_field_specific_and_deduplicated(self):
        c = Conversation("x")
        def message(mid, data):
            return {"type": "assistant", "message": {"id": mid, "usage": data, "content": []}}
        c.rows.extend([message("one", {"input_tokens": 8, "output_tokens": 1}),
                       message("one", {"input_tokens": 8, "output_tokens": 4}),
                       message("two", {"input_tokens": 7, "output_tokens": 2, "cache_read_input_tokens": 0})])
        usage = report(c, c)["usage"]
        self.assertEqual(15, usage["input_tokens"])
        self.assertEqual(6, usage["output_tokens"])
        self.assertIsNone(usage["cache_read_input_tokens"])
        c.rows.append(message(None, {"input_tokens": 8}))
        self.assertIsNone(report(c)["usage"]["input_tokens"])

    def test_local_call_and_provider_ids_can_repeat_in_independent_tasks(self):
        a, b = Conversation("a"), Conversation("b")
        for c in (a, b):
            c.prefix = "reused-provider-id"
            c.read("same")
            c.read("same")
            for row in c.rows:
                if row["type"] == "assistant":
                    row["message"]["usage"] = {"input_tokens": 2}
        result = report(a, a, b)
        self.assertEqual(2, result["findings"][0]["count"])
        self.assertEqual(8, result["usage"]["input_tokens"])
        self.assertEqual(2, result["tasksReviewed"])

    def test_changing_daily_inputs_require_a_matching_operation_or_dataset(self):
        def reports(command):
            jobs = []
            for day in range(3):
                c = Conversation(str(day))
                c.read("raw rows", path=f"input-{day}.csv")
                c.tool("Bash", {"command": command}, "ok")
                c.tool("Write", {"file_path": "report.html", "content": "ok"}, "saved")
                c.read("ok", path="report.html")
                jobs.append(c)
            return report(*jobs)
        self.assertEqual([], reports("python main.py")["findings"])
        self.assertEqual(3, reports("python normalize_production.py")["findings"][0]["count"])
        jobs = []
        for day in range(3):
            c = Conversation(str(day))
            c.tool("mcp__warehouse__run_sql", {"sql": f"query {day}"}, '{"complete": true}')
            c.tool("Write", {"file_path": "report.html", "content": "ok"}, "saved")
            c.read("ok", path="report.html")
            jobs.append(c)
        self.assertEqual([], report(*jobs)["findings"])

    def test_existing_invocation_is_not_an_invitation_to_duplicate_the_skill(self):
        jobs = []
        for day in range(3):
            c = Conversation(str(day))
            c.tool("Skill", {"skill": "private-company-skill"}, "ok")
            c.tool("Bash", {"command": "python oracle-query/scripts/query.py execute --id 1"}, '{"ok":true,"complete":true,"savedRows":6}')
            jobs.append(c)
        summary = report(*jobs, installed=["oracle-query", "private-company-skill"])["findings"][0]
        self.assertIn("이미 호출", summary["action"])
        self.assertEqual(["oracle-query", "private-company-skill"], summary["installedSkills"])


if __name__ == "__main__":
    unittest.main()
