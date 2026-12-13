"""Extract bounded observations from Claude Code events without exporting transcript text."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import ntpath
import os
import re
import shlex


TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
LARGE_TEXT = 12_000
MIN_REPETITIONS = 3
FORMATS = {"csv", "xlsx", "tsv", "json", "jsonl", "html", "pptx", "py", "sql", "md"}
DATA_FORMATS = {"csv", "tsv", "json", "jsonl"}
SKILLS = {"html-report", "presentation", "excel-to-pipeline", "datalake-query", "oracle-query", "ehub-query",
          "asset-factory", "fast-anything", "file-organizer", "huashu-presentation", "karpathy-guidelines",
          "web-api-discovery", "web-interface", "website-rebuild", "work-context-catalog"}
SKILL_SLUG = r"[a-z0-9][a-z0-9-]{0,63}"
SKILL_ROOT = re.compile(rf"(?:^|/)(?:\.claude/skills|standalone-skills|source/skills)/({SKILL_SLUG})(?:/|$)", re.I)
STAGE_NAMES = {"python": "Python 처리", "query": "데이터 조회", "check": "테스트"}
UNCHANGED = re.compile(r"^\s*(?:\[|<system-reminder>)?(?:file (?:unchanged|has not changed|hasn't changed)|unchanged since last read)", re.I)


def digest(value):
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).digest()


def result_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str) for b in value):
        return "\n".join(b["text"] for b in value)
    return ""


def path_info(path, cwd):
    if not isinstance(path, str) or not path:
        return None, ""
    paths = ntpath if "\\" in path or "\\" in cwd or ntpath.splitdrive(cwd or path)[0] else os.path
    absolute = paths.normcase(paths.normpath(paths.join(cwd, path)))
    ext = paths.splitext(absolute)[1].lower().lstrip(".")
    return digest(absolute), ext if ext in FORMATS else ""


def body_hash(text):
    return digest(text.replace("\r\n", "\n").rstrip("\n"))


# Claude's Windows Bash tool often prefixes an otherwise direct call with cd.
# Only unwrap a single static directory change; do not interpret shell programs.
_WRAPPER = re.compile(r"""^\s*(?:cd|Set-Location)(?:\s+-LiteralPath)?\s+(?:"[^"\x60$\r\n]+"|'[^'\r\n]+'|[^\s\x60$;|&]+)\s*&&\s*""", re.I)


def direct_command(value):
    if not isinstance(value, str):
        return ""
    match = _WRAPPER.match(value)
    if match:
        command = value[match.end():]
        if not re.search(r"&&|[;\r\n|\x60]|\$\(", command):
            return command
        return ""
    return value


def python_script(command):
    """Only attribute the script argument, never a path in other arguments or echoed text."""
    if not isinstance(command, str) or ".py" not in command.lower():
        return "", []
    try:
        words = shlex.split(command.replace("\\", "/"))
    except ValueError:
        return "", []
    if words[:1] == ["&"]:
        words = words[1:]
    if not words or not re.fullmatch(r"(?:py|python(?:3(?:\.\d+)?)?)(?:\.exe)?", ntpath.basename(words[0]).lower()):
        return "", []
    index = 1
    while index < len(words):
        if words[index:index + 2] == ["-X", "utf8"]:
            index += 2
        elif words[index] in ("-B", "-Xutf8") or re.fullmatch(r"-3(?:\.\d+)?", words[index]):
            index += 1
        else:
            break
    if index >= len(words):
        return "", []
    return words[index].lower(), words[index + 1:]


def invokes_review(command, parsed=None):
    script, args = parsed if parsed is not None else python_script(command)
    roots = ("standalone-skills/workflow-review", "source/skills/workflow-review", ".claude/skills/workflow-review")
    if not any(("/" + script).endswith("/" + root + "/scripts/review.py") for root in roots) and script != "${claude_skill_dir}/scripts/review.py":
        return False
    if len(args) % 2 or any(k not in {"--scope", "--project", "--session-id", "--days", "--baseline-session"} for k in args[::2]):
        return False
    opts = dict(zip(args[::2], args[1::2]))
    return bool(opts.get("--project") and (opts.get("--session-id") or opts.get("--scope") in {"project", "session"}))


def query_backend(command):
    for slug in ("oracle-query", "datalake-query", "ehub-query"):
        if re.search(r"""(?:^|[/\s"'])""" + slug + r"/", command.lower().replace("\\", "/")):
            return slug
    return ""


def shell_stage(command):
    # Match executable invocations, never infer a test from echoing a command.
    if not isinstance(command, str):
        return "", None
    run = command.strip().lower()
    if re.match(r"^(?:pytest|(?:python(?:3|\.exe)?|py)\s+-m\s+(?:pytest|unittest))\b", run):
        return "check", None
    if not re.match(r"""^(?:&\s+)?["']?(?:[^"'\r\n]*[/\\])?(?:python(?:3(?:\.\d+)?|\.exe)?|py)["']?\s""", run):
        return "", None
    script = re.search(r"""(?:^|[/\\\s"'])([\w.-]+\.py)\b""", run)
    stem = script.group(1) if script else ""
    if stem == "query.py" and re.search(r"\b(?:execute|run)\b", run):
        identifier = re.search(r"(?:^|\s)--id\s+(\d+)\b", run)
        backend = query_backend(run)
        return "query", digest(backend + " query " + identifier.group(1)) if backend and identifier else None
    if stem in {"main.py", "run.py", "query.py", "report.py", "script.py", "temp.py"}:
        stem = ""
    return "python", digest(stem) if stem else None


def mcp_query(name, args):
    if not name.startswith("mcp__") or name.rsplit("__", 1)[-1] not in {"query_dataset", "execute_query", "run_sql"}:
        return None
    for key in ("dataset_key", "datasetKey", "dataset", "key", "query_id", "queryId"):
        value = args.get(key)
        if type(value) in (str, int) and value != "":
            return digest(name + ":" + str(value))
    return None


@dataclass
class Task:
    reference: str
    key: object
    audit: bool = False
    uncertain: bool = False
    pending: dict = field(default_factory=dict)
    reads: dict = field(default_factory=dict)
    writes: dict = field(default_factory=dict)
    stages: list = field(default_factory=list)
    sources: set = field(default_factory=set)
    operations: set = field(default_factory=set)
    tool_skills: set = field(default_factory=set)
    observations: dict = field(default_factory=dict)
    message_ids: set = field(default_factory=set)
    unidentified: int = 0
    proof: str = ""
    seen_calls: set = field(default_factory=set)
    last_failure: object = None
    last_call: str = ""
    skill_events: dict = field(default_factory=dict)


def skill_key(name):
    return "skill@" + digest(name).hex()


def skill_path(value, *, directory=False):
    if not isinstance(value, str):
        return ""
    path = value.replace("\\", "/").lower().rstrip("/")
    if ".." in path.split("/"):
        return ""
    found = SKILL_ROOT.search(path)
    if found:
        tail = path[found.end():]
        if directory and not tail:
            return found[1]
        if not directory and (tail == "skill.md" or tail.startswith(("scripts/", "references/", "source/skills/" + found[1] + "/"))):
            return found[1]
    return ""


def skill_event(task, key, slug, kind, size=None):
    if slug == "workflow-review":
        task.audit = True
    elif re.fullmatch(SKILL_SLUG, slug):
        task.skill_events[key] = (skill_key(slug), kind, size, "pending" if size is None else "observed", None)


def skill_attachment(row):
    # Claude Code can inject a skill body separately from the small Skill receipt.
    if row.get("type") != "user" or not row.get("isMeta"):
        return None
    message = row.get("message")
    text = result_text(message.get("content")) if isinstance(message, dict) else ""
    prefix = "Base directory for this skill: "
    if not text.startswith(prefix):
        return None
    slug = skill_path(text[len(prefix):].split("\n", 1)[0].strip(), directory=True)
    return (slug, len(text)) if slug else None


def stage(task, value):
    # Very long and highly mixed requests lack a reliable reusable signature.
    if value and (not task.stages or task.stages[-1] != value):
        if len(task.stages) >= 16:
            task.uncertain = True
        else:
            task.stages.append(value)


def record_call(task, block, cwd, timestamp=None):
    name = block.get("name")
    args = block.get("input")
    if not isinstance(name, str) or not isinstance(args, dict):
        return
    path, ext = path_info(args.get("file_path"), cwd)
    detail = None
    if name == "Read":
        limits = (args.get("offset", 1), args.get("limit"), args.get("pages"))
        if not all(x is None or type(x) in (str, int) for x in limits):
            return
        detail = limits
        skill_event(task, block["id"], skill_path(args.get("file_path")), "read")
    elif name == "Skill":
        skill = args.get("skill")
        if not isinstance(skill, str):
            return
        slug = skill.rsplit(":", 1)[-1]
        if slug == "workflow-review":
            task.audit = True
        detail = skill_key(slug)
        skill_event(task, block["id"], slug, "invoke")
    elif name in {"Bash", "PowerShell"}:
        command = direct_command(args.get("command"))
        parsed = python_script(command)
        if invokes_review(None, parsed):
            task.audit = True
            return
        script, _ = parsed
        if "/scripts/" in script and script.endswith(".py"):
            skill_event(task, block["id"], skill_path(script), "runner")
        detail = shell_stage(command)
        if detail[0] == "query":
            backend = query_backend(command)
            if backend:
                task.tool_skills.add(backend)
        task.reads.clear()  # A shell command may have changed any file.
        task.writes.clear()
    elif name in {"Edit", "Write", "MultiEdit", "NotebookEdit"}:
        # A read returning after a parallel edit must not match the old payload.
        task.reads.clear()
        task.writes.pop(path, None)
        if name == "Write" and isinstance(args.get("content"), str):
            detail = body_hash(args["content"])
    elif name.startswith("mcp__"):
        detail = mcp_query(name, args)
    if name != "Read":
        task.proof = ""
    # Compare only sequential calls. Never keep raw commands in the review.
    signature = None
    if not task.pending and (name in {"Read", "Bash", "PowerShell"} or name.startswith("mcp__")):
        try:
            signature = digest(json.dumps([cwd, name, args], ensure_ascii=False, sort_keys=True))
        except (ValueError, RecursionError):
            pass
    previous = task.last_failure
    task.last_failure = None
    task.last_call = block["id"]
    task.pending[block["id"]] = (name, path, ext, detail, signature, previous, timestamp)


def small_receipt(text):
    if len(text) > 32_000 or not text.lstrip().startswith("{"):
        return {}
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return obj if isinstance(obj, dict) else {}


def observed_ms(start, end):
    """A recorded round trip includes scheduling. Do not infer CPU time or add parallel calls."""
    if not all(isinstance(t, str) and len(t) <= 48 for t in (start, end)):
        return None
    try:
        a, b = datetime.fromisoformat(start), datetime.fromisoformat(end)
        if a.tzinfo and b.tzinfo and b >= a:
            return round((b - a).total_seconds() * 1000)
    except (ValueError, OverflowError):
        pass
    return None


def record_result(task, block, timestamp=None):
    call_id = block.get("tool_use_id")
    call = task.pending.pop(call_id, None) if isinstance(call_id, str) else None
    if not call:
        return
    name, path, ext, detail, signature, previous, start = call
    text = result_text(block.get("content"))
    source = "file" if name == "Read" else "mcp" if name.startswith("mcp__") else "shell"
    receipt = small_receipt(text) if name in {"Bash", "PowerShell", "Skill"} or name.startswith("mcp__") else {}
    status = receipt.get("status")
    waiting = status in ("approval_required", "large_query_approval_required", "input_required", "needs_input", "query_selection_required")
    failed = block.get("is_error") or receipt.get("isError") is True or status in ("failed", "error") or receipt.get("ok") is False
    if call_id in task.skill_events:
        linked, kind, _, _, _ = task.skill_events[call_id]
        outcome = "waiting" if waiting else "failed" if failed else "partial" if status in ("partial", "review_required") or receipt.get("complete") is False else "observed"
        task.skill_events[call_id] = (linked, kind, len(text), outcome,
                                      None if waiting else observed_ms(start, timestamp))
    if waiting:
        task.uncertain = True
        return
    if failed:
        task.uncertain = True
        if signature and text and task.last_call == call_id:
            failure = (signature, digest(text))
            if previous == failure:
                task.observations[digest(call_id)] = ("repeated_failure", len(text), source)
            task.last_failure = failure
        return
    if len(text) >= LARGE_TEXT and (name in {"Bash", "PowerShell"} or name.startswith("mcp__")):
        task.observations[digest(call_id)] = ("large_data", len(text), source)
    if name == "Read" and path and text:
        if UNCHANGED.match(text) or text.lstrip().startswith("<system-reminder>"):
            return
        key = (path, detail)
        fingerprint = digest(text)
        if task.reads.get(key) == fingerprint:
            task.observations[digest(call_id)] = ("duplicate_read", len(text), source)
        elif ext in DATA_FORMATS and len(text) >= LARGE_TEXT:
            task.observations[digest(call_id)] = ("large_data", len(text), source)
        task.reads[key] = fingerprint
        if path in task.writes:
            # Read normally prefixes each line with its number and a tab.
            plain = re.sub(r"(?m)^\s*\d+(?:\t|→)", "", text)
            task.proof = "쓴 파일과 읽은 내용 일치" if task.writes[path] in {body_hash(text), body_hash(plain)} else ""
        elif ext:
            stage(task, "read:" + ext)
            task.sources.add(path)
            task.proof = ""
    elif name == "Write" and path and ext:
        stage(task, "write:" + ext)
        if detail:
            task.writes[path] = detail
    elif name in {"Edit", "MultiEdit"} and ext:
        stage(task, "edit:" + ext)
    elif name == "Skill" and detail:
        stage(task, detail)
    elif name.startswith("mcp__") and name.rsplit("__", 1)[-1] in {"query_dataset", "execute_query", "run_sql"}:
        if receipt.get("ok") is False or receipt.get("complete") is False:
            task.uncertain = True
            return
        if receipt.get("complete") is True:
            stage(task, "query")
            if detail:
                task.operations.add(detail)
            task.proof = "조회 완료 응답"
    elif name in {"Bash", "PowerShell"} and detail:
        action, anchor = detail
        if receipt.get("ok") is False or receipt.get("complete") is False or status in ("partial", "review_required"):
            task.uncertain = True
            return
        stage(task, action)
        if anchor:
            task.operations.add(anchor)
        if action == "check" and re.search(r"\b[1-9]\d* passed\b|^OK\s*$", text, re.M):
            task.proof = "테스트 통과"
        elif action and receipt.get("ok") is True:
            for field_name in ("outputPath", "filePath"):
                _, suffix = path_info(receipt.get(field_name), "")
                if suffix:
                    stage(task, "write:" + suffix)
                    task.proof = "결과 파일 생성 응답"
            if action == "query" and receipt.get("complete") is True and type(receipt.get("savedRows")) is int:
                task.proof = "조회 완료 응답"


def finish(task, review):
    if task is None:
        return
    if task.audit:
        for mid in task.message_ids:
            review["usage"].pop(mid, None)
        review["unidentified"] -= task.unidentified
        return
    owner = task.key or task.reference
    review["tasks"].add(owner)
    count = len(task.seen_calls)
    if count > review.get("busiestTask", {}).get("toolCalls", 0):
        review["busiestTask"] = {"toolCalls": count, "evidence": [task.reference]}
    for key, event in task.skill_events.items():
        review["skill_events"][owner, digest(key)] = (*event[:4], task.reference, event[4])
    for key, (kind, size, source) in task.observations.items():
        review["observations"][owner, key] = kind, size, task.reference, source
    specific = any(s == "query" or s.startswith(("skill@", "write:")) or s in {"read:csv", "read:xlsx", "read:tsv", "read:sql"} for s in task.stages)
    skills = {s for s in task.stages if s.startswith("skill@")}
    # A known dataset or processing script is stronger evidence than a dated input name.
    anchors = task.operations or task.sources or (skills if len(skills) > 1 else ())
    if specific and task.proof and not task.uncertain and not task.pending and task.key and anchors and len(set(task.stages)) >= 2:
        signature = tuple(task.stages), frozenset(anchors), frozenset(task.tool_skills)
        review["workflows"].append((signature, task.key, task.reference, task.proof))


def analyze(rows, label):
    """Analyze one caller-scoped stream; only summarize() returns displayable fields."""
    label = label if isinstance(label, str) and re.fullmatch(r"S[0-9]{1,6}", label) else "S?"
    review = {"observations": {}, "workflows": [], "usage": {}, "skill_events": {},
              "unidentified": 0, "tasks": set()}
    task = None
    seen_prompts = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("isSidechain"):
            continue
        if row.get("subtype") == "compact_boundary" or row.get("isCompactSummary"):
            if task:
                task.reads.clear()
                task.pending.clear()
                task.last_failure = None
                task.writes.clear()
                task.uncertain = True
            continue
        msg = row.get("message")
        if row.get("isMeta"):
            attachment = skill_attachment(row)
            if task and attachment:
                slug, size = attachment
                key = row.get("uuid")
                skill_event(task, "meta:" + (key if isinstance(key, str) else str(len(task.skill_events))), slug, "body", size)
            continue
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        blocks = [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []
        if row.get("type") == "user":
            results = [item for item in blocks if item.get("type") == "tool_result"]
            if results:
                if task and not task.audit:
                    for item in results:
                        record_result(task, item, row.get("timestamp"))
                continue
            prompt = content if isinstance(content, str) else " ".join(b["text"] for b in blocks if isinstance(b.get("text"), str))
            if not prompt.strip():
                continue
            uid = row.get("uuid")
            key = digest(uid) if isinstance(uid, str) and uid else None
            if key and key in seen_prompts:
                continue
            seen_prompts.add(key)
            finish(task, review)
            task = Task(f"{label}/T{len(review['tasks']) + 1}", key)
            command = re.match(rf"\s*(?:<command-message>[^<]{{1,128}}</command-message>\s*)?"
                               rf"<command-name>/({SKILL_SLUG})</command-name>", prompt)
            plain = re.match(rf"\s*/({SKILL_SLUG})(?=\s|$)", prompt)
            name = (command or plain)[1] if command or plain else ""
            task.audit = name == "workflow-review"
            if name in SKILLS:
                skill_event(task, "slash", name, "invoke", 0)
        elif row.get("type") == "assistant":
            identifier = msg.get("id")
            if isinstance(identifier, str) and identifier:
                owner = (task.key or task.reference) if task else label
                message_key = (owner, digest(identifier))
                if task:
                    task.message_ids.add(message_key)
                tokens = review["usage"].setdefault(message_key, {})
                usage = msg.get("usage")
                if isinstance(usage, dict):
                    for field_name in TOKEN_FIELDS:
                        n = usage.get(field_name)
                        if type(n) is int and n >= 0:
                            tokens[field_name] = max(tokens.get(field_name, 0), n)
            else:
                review["unidentified"] += 1
                if task:
                    task.unidentified += 1
            for block in blocks:
                call = block.get("id")
                if not task or task.audit or block.get("type") != "tool_use" or not isinstance(call, str) or not call or call in task.seen_calls:
                    continue
                task.seen_calls.add(call)
                cwd = row.get("cwd")
                record_call(task, block, cwd if isinstance(cwd, str) else "", row.get("timestamp"))
    finish(task, review)
    return review


def stage_label(value, named_skills):
    if value.startswith("skill@"):
        return named_skills.get(value, "스킬 호출")
    if ":" in value:
        action, ext = value.split(":")
        return f"{ext.upper()} " + {"read": "읽기", "write": "생성", "edit": "수정"}[action]
    return STAGE_NAMES.get(value, value)


def skill_load(reviews, named_skills):
    """Directly linked observations only. Never assign a whole turn to the last skill."""
    events, totals = {}, {}
    observations = {}
    for review in reviews:
        observations.update(review["observations"])
        for key, event in review["skill_events"].items():
            if key not in events or events[key][3] == "pending":
                events[key] = event
    for key, (skill, kind, size, outcome, reference, elapsed) in events.items():
        item = totals.setdefault(skill, {"skill": named_skills.get(skill), "invocations": 0,
            "runnerCalls": 0, "materialReads": 0, "materialChars": 0, "responseChars": 0,
            "failures": 0, "evidence": []})
        if reference not in item["evidence"] and len(item["evidence"]) < 2:
            item["evidence"].append(reference)
        metric = {"invoke": "invocations", "runner": "runnerCalls", "read": "materialReads", "body": "materialReads"}[kind]
        item[metric] += 1
        if elapsed is not None:
            item["timedCalls"] = item.get("timedCalls", 0) + 1
            if elapsed >= item.get("maxRoundTripMs", 0):
                item.update(maxRoundTripMs=elapsed, slowestEvidence=reference)
        item["materialChars" if kind in ("read", "body") else "responseChars"] += size or 0
        if outcome != "observed":
            field = "failures" if outcome == "failed" else outcome
            item[field] = item.get(field, 0) + 1
        review_kind = observations.get(key, (None,))[0]
        if review_kind in ("duplicate_read", "repeated_failure"):
            metric = "duplicateReads" if review_kind == "duplicate_read" else "repeatedFailures"
            item[metric] = item.get(metric, 0) + 1
            item.setdefault("_evidence", {}).setdefault(metric, reference)
        if size and size >= LARGE_TEXT and outcome == "observed":
            field = "largeMaterials" if kind in ("read", "body") else "largeResponses"
            item[field] = item.get(field, 0) + 1
            item.setdefault("_evidence", {}).setdefault(field, reference)
    ordered = sorted(totals.values(), key=lambda r: -(r["materialChars"] + r["responseChars"]))
    return {"skills": ordered[:12], "omitted": max(0, len(ordered) - 12)}


def trial(load):
    """A small change and a held-out check, never a claim of improvement."""
    for metric, proposal in (
        ("repeatedFailures", "같은 입력에서 같은 오류가 다시 나면 반복 실행 대신 원인과 수정할 입력을 먼저 안내합니다."),
        ("duplicateReads", "변경되지 않은 같은 범위는 한 요청 안에서 다시 읽지 않고 직전 결과를 이용합니다."),
        ("largeResponses", "전체 결과는 로컬에 보관하고 실행 응답에는 건수, 완료 여부, 파일 위치와 필요한 표본만 담습니다."),
        ("largeMaterials", "항상 필요한 규칙을 남기고 특정 상황에서만 쓰는 예시는 해당 단계에서만 읽습니다."),
    ):
        for item in load["skills"]:
            if item.get(metric):
                return {"skill": item["skill"], "signal": metric, "observed": item[metric],
                        "evidence": [item["_evidence"][metric]], "proposal": proposal,
                        "validation": "제안에 쓰지 않은 유사 업무로 전후 비교합니다. 결과와 권한 보호를 유지하고 해당 지표가 개선된 경우만 채택합니다.",
                        "status": "untested"}


def summarize(reviews, installed=()):
    reviews = list(reviews)
    usage, observations, workflows = {}, {}, defaultdict(dict)
    for review in reviews:
        for key, observation in review["observations"].items():
            observations.setdefault(key, observation)
        for signature, key, reference, proof in review["workflows"]:
            workflows[signature].setdefault(key, (reference, proof))
        for message, fields in review["usage"].items():
            merged = usage.setdefault(message, {})
            for k, n in fields.items():
                merged[k] = max(merged.get(k, 0), n)
    unidentified = sum(review["unidentified"] for review in reviews)
    tokens = {k: (sum(v[k] for v in usage.values()) if usage and not unidentified and all(k in v for v in usage.values()) else None) for k in TOKEN_FIELDS}
    tokens["messagesWithMissingUsage"] = sum(len(v) < len(TOKEN_FIELDS) for v in usage.values())
    tokens["unidentifiedAssistantRecords"] = unidentified
    findings = []
    installed = {name for name in installed if isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name)}
    named_skills = {skill_key(s): s for s in SKILLS | installed}
    for (steps, _, query_skills), occurrences in sorted(workflows.items(), key=lambda item: -len(item[1])):
        if len(occurrences) < MIN_REPETITIONS:
            continue
        invoked = {named_skills[s] for s in steps if s in named_skills}
        relevant = invoked.union(query_skills)
        if "write:html" in steps:
            relevant.add("html-report")
        if "write:pptx" in steps:
            relevant.add("presentation")
        installed_matches = sorted(relevant.intersection(installed))
        action = "같은 목적의 업무라면 자주 바꾸는 조건만 받는 절차로 저장할 수 있습니다."
        if installed_matches:
            action = "겹치는 단계를 처리하는 설치 스킬을 먼저 활용하고, 되풀이되는 연결 단계만 저장해 보세요."
        if invoked.intersection(installed_matches):
            action = "이 작업은 설치 스킬을 이미 호출했습니다. 사용 중인 스킬을 재사용하고 반복 수작업이 남은 단계만 묶어 보세요."
        if "query" in steps:
            action += " 조회 날짜와 필터를 적용해 매번 새 결과를 받으세요."
        findings.append({"kind": "recurring_workflow", "count": len(occurrences), "evidence": [r for r, _ in occurrences.values()][:3],
                         "steps": [stage_label(s, named_skills) for s in steps], "installedSkills": installed_matches,
                         "action": action, "evidenceBasis": sorted({proof for _, proof in occurrences.values()})})
        break
    for kind, action in (
        ("repeated_failure", "같은 입력에서 같은 오류가 이어졌습니다. 원인이나 조건이 바뀌었는지 확인하고 재시도하세요."),
        ("duplicate_read", "같은 요청에서는 이미 읽은 범위를 활용하고 수정된 부분만 다시 확인하세요."),
        ("large_data", "자료 전체를 볼 필요가 있는지 확인하세요. 원문은 로컬에 두고 Python으로 필요한 항목이나 예시 5행만 전달할 수 있습니다."),
    ):
        matching = [(size, ref, source) for candidate, size, ref, source in observations.values() if candidate == kind]
        if matching:
            by_source = defaultdict(int)
            for size, _, source in matching:
                by_source[source] += size
            findings.append({"kind": kind, "count": len(matching), "evidence": list(dict.fromkeys(ref for _, ref, _ in matching))[:3],
                             "observedChars": sum(by_source.values()), "charsBySource": dict(by_source), "action": action})
    load = skill_load(reviews, named_skills)
    result = {"findings": findings[:3], "usage": tokens, "tasksReviewed": len(set().union(*(r["tasks"] for r in reviews))),
              "skillLoad": load}
    peak = max((r.get("busiestTask", {}) for r in reviews), key=lambda t: t.get("toolCalls", 0), default={})
    if peak:
        result["busiestTask"] = peak
    candidate = trial(load)
    for item in load["skills"]:
        item.pop("_evidence", None)
    if candidate:
        result["experiment"] = candidate
    return result
