"""Sync the portable work inventory skill at build time, never in hooks."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'standalone-skills/work-context-catalog'
DEST = ROOT / 'company-agent-plugin/skills/work-context-catalog'
FILES = ('SKILL.md', 'scripts/work_catalog.py', 'scripts/work_process.py', 'scripts/work_execution.py', 'scripts/work_purpose.py', 'scripts/work_asset_evidence.py',
         'scripts/work_evidence.py', 'scripts/work_knowledge.py', 'scripts/work_structure.py',
         'scripts/work_glossary.py', 'scripts/work_report.py', 'scripts/work_account.py', 'scripts/work_candidates.py',
         'scripts/work_actions.py', 'scripts/work_skill_hints.py', 'scripts/work_sop.py', 'scripts/work_project_summary.py', 'scripts/work_naming.py',
         'scripts/work_decisions.py', 'scripts/work_conditions.py', 'scripts/work_flowchart.py', 'scripts/work_project_flow.py',
         'scripts/work_procedure.py', 'scripts/work_route_spec.py', 'scripts/work_decision_view.py',
         'scripts/work_rule_python.py', 'scripts/work_rule_excel.py', 'scripts/work_predicate.py',
         'scripts/work_rule_audit.py', 'scripts/work_request.py', 'scripts/work_request_history.py', 'scripts/work_history_links.py', 'references/logic.md',
         'references/collection.md', 'references/knowledge-analysis.md', 'references/beginner-guide.html', 'scripts/review_notes.py',
         'references/notes.md', 'references/note-format.md', 'references/knowledge-format.md', 'references/review.md',
         'assets/NotoSansKR-Variable.woff', 'assets/OFL.txt', 'assets/SOURCE.json')


def expected_files():
    expected = {}
    for name in FILES:
        content = (SOURCE / name).read_bytes()
        expected[name] = content if name.endswith('.woff') else content.replace(b'\r\n', b'\n')
    manifest = {'source': str(SOURCE.relative_to(ROOT)).replace('\\', '/'),
                'generatedBy': 'scripts/sync-work-context-skill.py',
                'files': {n: hashlib.sha256(b).hexdigest() for n,b in expected.items()}}
    expected['runtime-source.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2)+'\n').encode('utf-8')
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    changed = []
    for name, content in expected_files().items():
        target = DEST / name
        current = target.read_bytes() if target.is_file() else None
        if current is not None and not name.endswith('.woff'):
            current = current.replace(b'\r\n', b'\n')
        if current != content:
            changed.append(name)
            if not args.check:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
    if args.check and changed:
        print('Work context skill is stale: '+', '.join(changed))
        return 1
    print('Work context skill sources match.' if args.check else f'Work context skill synchronized: {len(changed)} files.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
