"""Profile a Python script with its normal arguments and summarize only project functions."""
import argparse
import json
from pathlib import Path
import pstats
import subprocess
import sys
import tempfile
import time


def profile(script, args, timeout=None, diagnostics=False):
    root = Path.cwd().resolve()
    # Let the target see the caller's working directory, argv and normal Python import paths.
    with tempfile.TemporaryDirectory(prefix="fast-anything-") as tmp:
        stats_file = Path(tmp, "profile.pstats")
        start = time.perf_counter()
        command = [sys.executable, "-m", "cProfile"]
        diag_file = Path(tmp, "error.json")
        if diagnostics:
            command = [sys.executable, str(Path(__file__).with_name("profile_diagnostic.py")), str(diag_file)]
        try:
            result = subprocess.run(
                [*command, "-o", str(stats_file), str(script), *args], timeout=timeout,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "timeout_seconds": timeout}, 124
        elapsed = time.perf_counter() - start
        if result.returncode:
            report = {"status": "target_failed", "exit_code": result.returncode}
            if diagnostics and diag_file.is_file() and diag_file.stat().st_size < 256:
                report["diagnostic"] = json.loads(diag_file.read_text(encoding="ascii"))
            return report, result.returncode
        if not stats_file.is_file() or not stats_file.stat().st_size:
            return {"status": "no_profile", "reason": "대상 프로그램이 측정 결과를 기록하지 않았습니다."}, 1
        stats = pstats.Stats(str(stats_file))

    functions, file_names = [], {}
    for (filename, line, name), (_, calls, own, cumulative, _) in stats.stats.items():
        if filename.startswith("<") or filename == "~" or name == "<module>":
            continue
        if filename not in file_names:
            path = Path(filename).resolve()
            relative = path.relative_to(root) if path.is_relative_to(root) else None
            if relative and any(part in {".venv", "venv", "site-packages"} for part in relative.parts):
                relative = None
            file_names[filename] = relative
        relative = file_names[filename]
        if relative is None:
            continue
        functions.append({
            "file": relative.as_posix(), "line": line, "name": name, "calls": calls,
            "self_seconds": round(own, 6), "cumulative_seconds": round(cumulative, 6),
        })
    functions.sort(key=lambda f: (-f["cumulative_seconds"], -f["self_seconds"], f["file"], f["line"]))
    return {"status": "measured", "wall_seconds_with_profiler": round(elapsed, 4),
            "top_self": max(functions, key=lambda f: f["self_seconds"], default=None),
            "project_functions": functions[:5]}, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, help="측정 프로세스의 최대 실행 시간(초)")
    parser.add_argument("--diagnostics", action="store_true", help="오류 유형과 대상 파일의 줄 번호만 표시")
    parser.add_argument("script", type=Path)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.timeout is not None and args.timeout < 1:
        parser.error("--timeout은 1초 이상입니다.")
    script = args.script.resolve()
    if not script.is_file():
        print("측정할 스크립트 파일을 찾을 수 없습니다.", file=sys.stderr)
        return 2
    if not script.is_relative_to(Path.cwd().resolve()):
        print("프로젝트 폴더에서 그 안의 스크립트를 지정해 주세요.", file=sys.stderr)
        return 2
    report, code = profile(script, args.arguments, args.timeout, args.diagnostics)
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
