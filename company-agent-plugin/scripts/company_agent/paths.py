from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Any


def local_io_path(path: Path, *, reserve: int = 0) -> Path:
    """Use Win32 long filenames for ordinary local I/O. Keep logical paths in receipts.

    reserve accounts for a child name that the caller (e.g. mkstemp) appends.
    Never reinterpret a UNC, device, parent-relative, or DOS-aliased path.
    """
    if os.name != "nt":
        return path
    name = str(path)
    # Even a supplementary-plane character occupies at most two UTF-16 units.
    if len(name) + reserve < 240 and (len(name) * 2 + reserve < 240 or name.isascii() or
            len(name.encode("utf-16-le", "surrogatepass")) // 2 + reserve < 240):
        return path
    if not path.is_absolute() or not re.fullmatch(r"[a-zA-Z]:", path.drive):
        return path
    is_reserved = getattr(os.path, "isreserved", None)
    for part in path.parts[1:]:
        if part in {".", ".."}:
            return path
        if is_reserved is not None:
            if is_reserved(part):
                return path
        elif (part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved() or
              any(ord(c) < 32 or c in '<>:"|?*' for c in part)):
            return path
    return Path("\\\\?\\" + name)


def local_resolved(path: Path, *, strict: bool = False) -> Path:
    """Resolve with the same I/O rules and return an ordinary display/comparison path."""
    io = local_io_path(path)
    result = io.resolve(strict=strict)
    if io != path and re.fullmatch(r"\\\\\?\\[a-zA-Z]:", result.drive):
        return Path(str(result)[4:])
    return result


def _windows_env_path(name: str, fallback: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else fallback


def user_state_root() -> Path:
    override = os.environ.get("COMPANY_AGENT_USER_STATE")
    if override:
        return Path(override).expanduser()
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "CompanyAgent"
    return Path.home() / ".company-agent"


def knowledge_base_root() -> Path | None:
    value = os.environ.get("COMPANY_AGENT_KNOWLEDGE_BASE")
    return Path(value).expanduser() if value else None


def ensure_user_layout(root: Path | None = None) -> dict[str, Path]:
    base = root or user_state_root()
    from .state_compatibility import check_state_compatibility
    check_state_compatibility(local_io_path(base, reserve=32))
    paths = {
        "root": base,
        "config": base / "config",
        "knowledge": base / "knowledge",
        "entries": base / "knowledge" / "entries",
        "overlays": base / "knowledge" / "overlays",
        "versions": base / "knowledge" / "versions",
        "conflicts": base / "knowledge" / "conflicts",
        "index": base / "knowledge" / "generated-index",
        "exports": base / "knowledge" / "exports",
        "sessions": base / "sessions",
        "personal_root": base / "personal-root",
        "personal_skills": base / "personal-root" / ".claude" / "skills",
        "tools": base / "tools",
        "mcp": base / "mcp",
        "memory": base / "memory",
        "memory_items": base / "memory" / "items",
        "memory_versions": base / "memory" / "versions",
        "memory_index": base / "memory" / "index",
        "tmp": base / "tmp",
        "ledger": base / "ledger",
    }
    for path in paths.values():
        local_io_path(path).mkdir(parents=True, exist_ok=True)
    return paths


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    folder = local_io_path(path.parent, reserve=16)
    folder.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".ca-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows scanners can momentarily hold the destination without sharing
        # delete access. Retry this SAME atomic replace only; never change ACL,
        # clear attributes, delete the destination, or fall back to truncation.
        for attempt in range(4):
            try:
                os.replace(temp_name, local_io_path(path))
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 3:
                    raise
                time.sleep(0.025 * (2 ** attempt))
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def atomic_write_json(path: Path, value: Any) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def load_json(path: Path, default: Any = None) -> Any:
    path = local_io_path(path)
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8-sig") as stream:
        return json.load(stream)
