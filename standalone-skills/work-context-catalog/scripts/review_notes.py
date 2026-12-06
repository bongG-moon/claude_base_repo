"""Review one knowledge folder or selected report candidates, without writes."""
import argparse
from collections import defaultdict, deque
from datetime import date
import json
import os
from pathlib import Path
import re
import stat


MAX_ENTRIES = 500
MAX_HEADER = 4096
FIELDS = {"scope", "status", "review_on", "source_id", "source_version", "depends_on"}
NAME = re.compile(r"[\w가-힣][\w가-힣.() -]{0,79}")


def checked_mode(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError("linked_path")
    return info.st_mode


def header(path):
    # The supported format is deliberately a subset of YAML, with flat fields.
    fields = {}
    left = MAX_HEADER
    with path.open("rb") as stream:
        while left:
            line = stream.readline(left + 1)
            if not line or len(line) > left:
                break
            raw = line.decode("utf-8-sig").rstrip("\r\n")
            if left == MAX_HEADER:
                if raw != "---":
                    break
            elif raw == "---":
                return fields
            else:
                key, sep, value = raw.partition(":")
                if sep and key in FIELDS:
                    if key in fields:
                        break
                    fields[key] = value.strip().strip("\"'")
            left -= len(line)
    raise ValueError("incomplete_header")


def checked_folder(root):
    if str(root).startswith(("//", "\\\\")) or ".." in root.parts:
        raise ValueError("invalid_root")
    root = root.absolute()
    for folder in (*reversed(root.parents), root):
        if not stat.S_ISDIR(checked_mode(folder)):
            raise ValueError("invalid_folder")
    return root


def selected_candidates(path, ids):
    """Keep report-local evidence references, not the complete session index."""
    if (not 1 <= len(ids) <= 5 or len(set(ids)) != len(ids)
            or not all(re.fullmatch(r"[MK](?:0[1-9]|[1-9][0-9]|100)", key) for key in ids)):
        raise ValueError("invalid_ids")
    path = checked_folder(path.parent) / path.name
    if path.suffix.lower() != ".json" or not stat.S_ISREG(checked_mode(path)):
        raise ValueError("invalid_file")
    cap = 8 * 1024 * 1024
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    if len(data) > cap:
        raise ValueError("oversize")
    report = json.loads(data.decode("utf-8-sig"))
    if (not isinstance(report, dict) or report.get("version") != 1
            or report.get("review_required") is not True
            or not isinstance(report.get("candidates"), list)):
        raise ValueError("invalid_report")
    selected = {}
    for row in report["candidates"]:
        if not isinstance(row, dict) or row.get("id") not in ids:
            continue
        key = row["id"]
        kind, status = (("personal-memory", "inactive") if key[0] == "M"
                        else ("personal-knowledge", "draft"))
        evidence, projects = row.get("evidence"), row.get("projects")
        if (key in selected or row.get("kind") != kind or row.get("status") != status
                or not isinstance(row.get("text"), str) or not 1 <= len(row["text"]) <= 512
                or not isinstance(evidence, list) or not 1 <= len(evidence) <= 5
                or not all(isinstance(e, str) and re.fullmatch(r"S[0-9]{2,6}:L[0-9]{1,10}", e) for e in evidence)
                or not isinstance(projects, list) or not projects
                or not all(isinstance(p, str) and re.fullmatch(r"P[0-9]{2,6}", p) for p in projects)):
            raise ValueError("invalid_candidate")
        selected[key] = dict(id=key, kind=kind, status=status, text=row["text"], evidence=evidence,
                             projects=projects[:5], omitted_projects=max(0, len(projects) - 5))
    if len(selected) != len(ids):
        raise ValueError("unknown_id")
    return {"status": "review_required", "saved": False, "partial": report.get("partial") is not False,
            "candidates": [selected[key] for key in ids]}


def review(root, scope, source=None):
    root = checked_folder(root)

    notes, uses = {}, defaultdict(set)
    skipped = excluded = 0
    limited = False
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_ENTRIES:
                limited = True
                break
            path = Path(entry.path)
            try:
                mode = checked_mode(path)
                if stat.S_ISDIR(mode):
                    skipped += 1
                    continue
                if path.suffix.lower() != ".md":
                    continue
                if not stat.S_ISREG(mode) or not NAME.fullmatch(path.stem):
                    raise ValueError("unsupported_file")
                meta = header(path)
                if (meta.get("scope") not in {"project", "personal"}
                        or meta.get("status") not in {"active", "draft", "deprecated"}):
                    raise ValueError("unsupported_note")
                if meta["scope"] != scope or meta["status"] != "active":
                    excluded += 1
                    continue
                if "review_on" in meta:
                    meta["review_on"] = date.fromisoformat(meta["review_on"])
                links = meta.get("depends_on", "[]")
                if not links.startswith("[") or not links.endswith("]"):
                    raise ValueError("invalid_links")
                ids = [s.strip().strip("\"'") for s in links[1:-1].split(",") if s.strip()]
                if not all(NAME.fullmatch(s) for s in ids):
                    raise ValueError("invalid_id")
                for key in ids:
                    uses[key].add(path.stem)
                notes[path.stem] = meta
            except (OSError, ValueError):
                skipped += 1

    candidates = {}
    today = date.today()
    matches = []
    if source:
        key, revision = source
        matches = sorted(k for k, note in notes.items() if note.get("source_id") == key)
        for k in matches:
            version = notes[k].get("source_version")
            if version != revision:
                candidates[k] = {"reason": "출처 버전 차이" if version else "기준 버전 미확인"}
    # Propagate actual version differences only. A reminder alone is not a change.
    pending = deque(k for k in candidates if notes[k].get("source_version"))
    visited = set(pending)
    while pending:
        key = pending.popleft()
        for dependent in sorted(uses[key] - visited):
            candidates[dependent] = {"reason": "변경 후보를 참조함", "via": key}
            visited.add(dependent)
            pending.append(dependent)
    for k in sorted(notes):
        if notes[k].get("review_on", date.max) <= today:
            candidates.setdefault(k, {"reason": "지정 검토일 도래"})
    missing = len(uses.keys() - notes.keys())
    return {
        "status": "partial" if limited or skipped or missing else "success",
        "scope": scope, "active": len(notes), "excluded": excluded,
        "skipped": skipped, "limitReached": limited, "unresolvedLinks": missing,
        "sourceMatches": len(matches) if source else None,
        "candidateCount": len(candidates),
        "candidates": [{"note": k, **v} for k, v in list(candidates.items())[:5]],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    target = cli.add_mutually_exclusive_group(required=True)
    target.add_argument("--root", type=Path)
    target.add_argument("--candidates", type=Path)
    cli.add_argument("--id", nargs="+", metavar="ID")
    cli.add_argument("--scope", choices=["project", "personal"])
    cli.add_argument("--source", nargs=2, metavar=("ID", "VERSION"))
    args = cli.parse_args()
    if args.candidates and (not args.id or args.scope or args.source):
        cli.error("--candidates requires only --id M01 K01 ...")
    if args.root and (not args.scope or args.id):
        cli.error("--root requires --scope and does not accept --id")
    try:
        if args.source and not all(s.strip() for s in args.source):
            raise ValueError("blank_id_or_version")
        result = (selected_candidates(args.candidates, args.id) if args.candidates
                  else review(args.root, args.scope, args.source))
    except (OSError, ValueError, RecursionError):
        reason = ("해당 회차의 개인화후보.json과 중복 없는 후보 ID 1~5개를 확인하세요."
                  if args.candidates else "지정한 로컬 지식 폴더와 출처 ID, 버전을 확인하세요.")
        result = {"status": "failed", "reason": reason}
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
