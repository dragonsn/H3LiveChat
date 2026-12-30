"""Private subprocess entry point for offline neural rendering."""
import json
from pathlib import Path
import sys
import traceback

from .dlss5 import worker
from .offline_gpu import join_worker_scope


if __name__ == "__main__":
    root, source, stage = map(Path, sys.argv[1:4])
    try:
        join_worker_scope()
        worker(root, source, stage, json.loads(sys.argv[4]))
    except Exception:
        stage.with_suffix(".error").write_text(traceback.format_exc(), encoding="utf-8")
        raise
