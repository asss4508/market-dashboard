"""Run the existing private KRX collector from Windows Task Scheduler via pythonw."""

import json
from pathlib import Path
import subprocess
import sys


def main():
    if len(sys.argv) != 3:
        return 2
    node, collector = map(Path, sys.argv[1:])
    try:
        completed = subprocess.run(
            [node, collector],
            cwd=collector.parent.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=90,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode:
            return 1
        result = json.loads(completed.stdout)
        if not isinstance(result, dict) or not result.get("configured") or not result.get("rows"):
            return 1
        # A successful API call may have no newer report on a holiday or before release.
        errors = result["errors"]
        if not isinstance(errors, list) or not all(
            isinstance(message, str) and message.endswith("조회 기간에 신규 공표 자료 없음")
            for message in errors
        ):
            return 1
        return 0 if result.get("status") in {"live", "partial", "snapshot"} else 1
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return 1


if __name__ == "__main__":
    sys.exit(main())
