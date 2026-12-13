"""Offline checks for the two Markdown skills and the examples shipped with them.

The examples exercise the handoff contracts. They do not assess model quality.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "standalone-skills"
sys.path.insert(0, str(ROOT / "company-agent-plugin/scripts"))
from company_agent.frontmatter import parse_frontmatter_text  # noqa: E402


def source(slug: str, relative: str = "SKILL.md") -> str:
    return (SKILLS / slug / relative).read_text(encoding="utf-8")


def rows(markdown: str) -> list[list[str]]:
    return [[field.strip() for field in line.strip("|").split("|")]
            for line in markdown.splitlines() if line.startswith("|") and line.endswith("|")]


class PlanningAndMinutesTests(unittest.TestCase):
    def test_entry_points_are_standalone_and_examples_follow_the_declared_schema(self):
        for slug in ("report-planner", "meeting-actions"):
            with self.subTest(slug=slug):
                meta, body = parse_frontmatter_text(source(slug))
                self.assertEqual(slug, meta["name"])
                self.assertTrue(meta["description"].strip())
                self.assertFalse(set(meta) & {"model", "hooks", "agent", "context", "allowed-tools"})
                self.assertIn(slug + "/outputs/", body)
                self.assertIn("references/example.md", re.findall(r"\]\(([^)]+)\)", body))
                header, separator = rows(body)
                for line in rows(source(slug, "references/example.md")):
                    self.assertEqual(len(header), len(line))
                    if line[0] in ("ID", "장"):
                        self.assertEqual(header, line)
                    elif line[0].startswith("-"):
                        self.assertEqual(separator, line)
                    else:
                        self.assertTrue(all(line))

    def test_decision_brief_keeps_both_denominators_and_distinguishes_a_hypothesis(self):
        example = source("report-planner", "references/example.md")
        baseline, comparison = rows(example)[2:]
        pairs = re.findall(r"([\d,]+) ÷ ([\d,]+)", baseline[2].replace(",", ""))
        before, after = [100 * Fraction(int(y), int(n)) for y, n in pairs]
        self.assertIn(f"{before}%", baseline[1])
        self.assertIn(f"{after}%", baseline[1])
        self.assertIn(f"{after - before}%p".replace("-", "−"), baseline[2])
        self.assertIn("메모 A", baseline[2])
        self.assertIn("메모 B", comparison[2])
        self.assertIn("가설", comparison[2])
        self.assertNotIn("원인입니다", comparison[1])

    def test_action_ledger_keeps_unmentioned_open_items_and_never_reuses_closed_ids(self):
        example = source("meeting-actions", "references/example.md")
        earlier, later = example.split("## 정리 결과")
        old = {a[0]: a for a in rows(earlier)[2:]}
        actions = rows(later)[2:]
        new = {a[0]: a for a in actions}
        self.assertEqual(len(actions), len(new))
        self.assertEqual({"A01", "A02", "A04"}, set(new))
        self.assertEqual(old["A01"][1:3], new["A01"][1:3])
        self.assertEqual("12월 10일", new["A01"][3])
        self.assertIn(old["A01"][3], new["A01"][5])
        self.assertEqual(old["A02"][:5], new["A02"][:5])
        self.assertIn("이월", new["A02"][5])
        self.assertEqual(["미정", "미정"], new["A04"][2:4])
        self.assertNotIn("교대", " ".join(a[1] for a in actions))


if __name__ == "__main__":
    unittest.main()
