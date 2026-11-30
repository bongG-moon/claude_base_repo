"""Optional cProfile entry point that records no exception messages or local values."""
import cProfile
import builtins
import json
from pathlib import Path
import sys


if __name__ == "__main__":
    destination = Path(sys.argv.pop(1))
    target = str(Path(sys.argv[3]).resolve())
    try:
        cProfile.main()
    except Exception as error:
        kind = type(error)
        label = kind.__name__ if getattr(builtins, kind.__name__, None) is kind else "ApplicationError"
        line = None
        frames = error.__traceback__
        while frames:
            if frames.tb_frame.f_code.co_filename == target:
                line = frames.tb_lineno
            frames = frames.tb_next
        destination.write_text(json.dumps({"error_type": label, "target_line": line}), encoding="ascii")
        sys.exit(1)
