"""Read bounded, project-scoped Claude Code transcripts only on explicit invocation."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import time

from patterns import analyze, summarize


SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
MAX_FILES = 40
MAX_ENTRIES = 4096
MAX_BYTES = 48 * 1024 * 1024
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024
MAX_LINES = 60000
RESET = {"type": "system", "subtype": "compact_boundary"}


def io_path(path):
    """Allow a long local config path on Windows with legacy MAX_PATH enabled."""
    if os.name == "nt":
        value = str(path)
        if value.startswith("\\\\?\\"):
            return path
        if value.startswith("\\\\"):
            return Path("\\\\?\\UNC\\" + value[2:])
        return Path("\\\\?\\" + value)
    return path


def project_key(project):
    # Claude sanitizes JS strings (UTF-16 units) for its on-disk project key.
    raw = str(project).encode("utf-16-le", errors="surrogatepass")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    return "".join(chr(n) if n < 128 and chr(n).isalnum() else "-" for n in units)


def project_folder(config, project):
    root = config / "projects"
    key = project_key(project)
    if len(key) <= 200:
        return root / key
    # Long keys have a runtime-specific hash suffix. Inspect directory names only;
    # an ambiguous match is never permission to open several project stores.
    safe_stat(root)
    prefix = os.path.normcase(key[:200] + "-")
    candidate = None
    with os.scandir(root) as entries:
        for i, entry in enumerate(entries):
            if i >= MAX_ENTRIES:
                raise ValueError("ambiguous_project")
            if os.path.normcase(entry.name).startswith(prefix):
                if candidate is not None:
                    raise ValueError("ambiguous_project")
                candidate = root / entry.name
    if candidate is None:
        raise FileNotFoundError()
    return candidate


def safe_stat(path):
    """Refuse links and Windows reparse points in every component."""
    for entry in (*reversed(path.parents), path):
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("linked_path")
    return info


def same_project(cwd, project):
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return False
    return os.path.normcase(os.path.normpath(cwd)) == os.path.normcase(str(project))


def installed_names(project, config=None):
    roots = [project / ".claude" / "skills"]
    if config is not None:
        roots.append(Path(os.path.abspath(config)) / "skills")
    return sorted(set().union(*(manifest_names(root) for root in roots)))


def manifest_names(root):
    names = set()
    try:
        safe_stat(root)
        with os.scandir(root) as entries:
            for n, entry in enumerate(entries):
                if n >= 512:
                    break
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", entry.name):
                    continue
                try:
                    if stat.S_ISREG(safe_stat(root / entry.name / "SKILL.md").st_mode):
                        names.add(entry.name)
                except (OSError, ValueError):
                    continue
    except (OSError, ValueError):
        pass
    return sorted(names)


def project_files(folder, since, reasons):
    recent = []
    with os.scandir(folder) as entries:
        for i, entry in enumerate(entries):
            if i >= MAX_ENTRIES:
                reasons.add("directory_entry_limit")
                break
            path = Path(entry.path)
            if path.suffix != ".jsonl" or not SESSION_ID.fullmatch(path.stem):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) and info.st_mtime >= since:
                    recent.append((info.st_mtime, path))
            except OSError:
                reasons.add("unreadable_file")
    recent.sort(reverse=True)
    if len(recent) > MAX_FILES:
        reasons.add("session_limit")
    return [path for _, path in recent[:MAX_FILES]]


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.timestamp() if dt.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def transcript_rows(path, project, since, coverage, reasons, observed):
    """Use a fixed-size snapshot, even when Claude appends to an active file."""
    info = safe_stat(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not_regular")
    end = info.st_size
    amount = min(end, MAX_FILE_BYTES, MAX_BYTES - coverage["bytesRead"])
    start = end - amount
    if start:
        reasons.add("byte_limit")
    bound = False
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("file_changed")
        stream.seek(start)
        # If starting mid-file, discard the first (possibly partial) record.
        discard = bool(start)
        while stream.tell() < end:
            if coverage["linesRead"] >= MAX_LINES:
                reasons.add("line_limit")
                break
            size = min(end - stream.tell(), MAX_LINE_BYTES + 1)
            part = stream.readline(size)
            if not part:
                reasons.add("file_changed")
                break
            coverage["bytesRead"] += len(part)
            if len(part) > MAX_LINE_BYTES:
                reasons.add("oversized_line")
                if not discard and bound:
                    yield RESET
                discard = True
            if discard:
                discard = not part.endswith(b"\n")
                continue
            coverage["linesRead"] += 1
            try:
                record = json.loads(part)
            except (ValueError, UnicodeError, RecursionError):
                reasons.add("unreadable_record")
                if bound:
                    yield RESET
                continue
            if not isinstance(record, dict) or record.get("type") not in {"user", "assistant", "system"}:
                continue
            if record.get("isSidechain"):
                continue
            sid, cwd = record.get("sessionId"), record.get("cwd")
            id_mismatch = sid is not None and (
                not isinstance(sid, str) or sid.lower() != path.stem.lower())
            if id_mismatch or (cwd is not None and not same_project(cwd, project)):
                # Names can collide after sanitization; a foreign header is not evidence.
                if not bound:
                    return
                yield RESET
                bound = False
                continue
            if not bound:
                if not same_project(cwd, project):
                    continue
                bound = True
            when = timestamp(record.get("timestamp"))
            if since is not None:
                if when is None:
                    reasons.add("unknown_timestamp")
                if when is None or when < since:
                    continue
            if record.get("isMeta") and not record.get("isCompactSummary"):
                # The analyzer only recognizes an explicit skill directory in this metadata.
                if record.get("type") != "user" or not isinstance(record.get("message"), dict):
                    continue
                payload = record["message"].get("content")
                if isinstance(payload, list) and payload and isinstance(payload[0], dict):
                    payload = payload[0].get("text")
                if not isinstance(payload, str) or not payload.startswith("Base directory for this skill: "):
                    continue
            observed["records"] += 1
            if when is not None:
                observed["latest"] = max(when, observed.get("latest", when))
            yield record


def review(scope, project, session_id, days, config):
    coverage = {"sessions": 0, "records": 0, "bytesRead": 0, "linesRead": 0}
    reasons = set()
    def unavailable(reason):
        return {"status": "needs_input", "scope": scope, "reason": reason,
                "nextAction": "스킬을 연 원래 프로젝트에서 현재 세션 식별자와 로컬 대화 기록의 사용 가능 여부를 확인하세요.",
                "coverage": coverage, "findings": []}

    if scope == "session" and not SESSION_ID.fullmatch(session_id or ""):
        return unavailable("current_session_id_required")
    if not 1 <= days <= 30:
        return unavailable("days_must_be_1_to_30")
    project = Path(os.path.abspath(project))
    if not project.is_dir():
        return unavailable("project_not_found")
    since = time.time() - days * 86400 if scope == "project" else None
    try:
        folder = project_folder(io_path(Path(os.path.abspath(config))), project)
        safe_stat(folder)
        paths = project_files(folder, since, reasons) if scope == "project" else [
            folder / (session_id + ".jsonl")]
    except (OSError, ValueError):
        return unavailable("project_transcripts_unavailable")
    reviews = []
    sources = {}
    for path in paths:
        if coverage["bytesRead"] >= MAX_BYTES or coverage["linesRead"] >= MAX_LINES:
            reasons.add("scan_limit")
            break
        observed = {"records": 0}
        label = f"S{len(reviews) + 1}"
        try:
            result = analyze(transcript_rows(path, project, since, coverage, reasons, observed),
                             label)
        except (OSError, ValueError) as error:
            if isinstance(error, FileNotFoundError) and scope == "session":
                return unavailable("current_transcript_unavailable")
            reasons.add("unreadable_file")
            continue
        if observed["records"]:
            reviews.append(result)
            coverage["records"] += observed["records"]
            sources[label] = {"sessionPrefix": path.stem[:8]}
            if "latest" in observed:
                sources[label]["lastRecordDateUtc"] = datetime.fromtimestamp(
                    observed["latest"], tz=timezone.utc).date().isoformat()
    coverage["sessions"] = len(reviews)
    if not reviews and not reasons and scope == "session":
        return unavailable("current_session_not_verified")
    result = summarize(reviews, installed=installed_names(project, config))
    entries = result.get("findings", []) + result.get("skillLoad", {}).get("skills", []) + [result.get("experiment", {}), result.get("busiestTask", {})]
    used = {ref.partition("/")[0] for finding in entries
            for ref in finding.get("evidence", [])}
    result["evidenceSessions"] = {label: info for label, info in sources.items() if label in used}
    result.update(scope=scope, status="partial" if reasons else "success", coverage=coverage,
                  limitations=sorted(reasons))
    if scope == "project":
        result["days"] = days
    return result


def compare(current, baseline):
    """Report only observable deltas. Equivalence and a holdout cannot be inferred from IDs."""
    if any(data.get("status") != "success" for data in (baseline, current)):
        return {"status": "unavailable", "reason": "incomplete_session"}
    if not current["tasksReviewed"] or baseline["tasksReviewed"] != current["tasksReviewed"]:
        return {"status": "unavailable", "reason": "task_count_mismatch_or_empty"}
    def index(data):
        return {row["skill"]: row for row in data["skillLoad"]["skills"] if row["skill"]}
    before, after = index(baseline), index(current)
    deltas = []
    for name in sorted(before.keys() & after.keys()):
        fields = ("runnerCalls", "materialChars", "responseChars", "failures", "duplicateReads",
                  "repeatedFailures", "largeMaterials", "largeResponses", "partial", "waiting", "pending")
        delta = {k: after[name].get(k, 0) - before[name].get(k, 0) for k in fields}
        deltas.append({"skill": name, "delta": {k: n for k, n in delta.items() if n}})
    token_delta = {k: value - baseline["usage"][k] for k, value in current["usage"].items()
                   if k.endswith("_tokens") and value is not None and baseline["usage"].get(k) is not None}
    return {"status": "observed_only", "matched": deltas, "sessionTokenDelta": token_delta,
            "summary": "현재 기록에서 이전 기록을 뺀 값입니다. 업무 조건과 결과가 같은지 확인하기 전에는 개선으로 판단하지 않습니다."}


def main():
    parser = argparse.ArgumentParser(description="현재 세션 또는 지정한 프로젝트의 Claude Code 이용 방식 점검")
    parser.add_argument("--scope", choices=["session", "project"], default="session")
    parser.add_argument("--project", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    parser.add_argument("--session-id", default=os.environ.get("CLAUDE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID"))
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--baseline-session", help="전후 비교를 요청받은 경우에만 같은 프로젝트의 이전 대화 ID 지정")
    args = parser.parse_args()
    config = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    result = review(args.scope, args.project, args.session_id, args.days, config)
    if args.baseline_session is not None:
        if args.scope != "session" or not SESSION_ID.fullmatch(args.baseline_session) or args.baseline_session.lower() == (args.session_id or "").lower():
            result["comparison"] = {"status": "unavailable", "reason": "distinct_session_ids_required"}
        elif result["status"] != "success":
            result["comparison"] = {"status": "unavailable", "reason": "incomplete_session"}
        else:
            result["comparison"] = compare(result, review("session", args.project, args.baseline_session, args.days, config))
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
