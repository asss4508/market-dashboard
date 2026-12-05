"""Compare the public site's release marker with the verified dataset in Git."""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from check_refresh import attempt_time, dispatch_check
from recover_hourly import BRANCH, REPOSITORY, get, gh

PUBLICATION = "https://asss4508.github.io/market-dashboard/data/publication.json"


def published_tree(now):
    request = Request(f"{PUBLICATION}?check={int(now.timestamp()) // 300}",
                      headers={"Cache-Control": "no-cache"})
    try:
        with urlopen(request, timeout=20) as response:
            marker = json.loads(response.read(4096))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if not isinstance(marker, dict):
        raise ValueError("invalid publication marker")
    return marker.get("dataTree")


def inspect(now, read=get, public=published_tree):
    commit = read(f"commits?sha={BRANCH}&path=data&per_page=1")[0]["commit"]
    committed = attempt_time(commit["committer"]["date"])
    if committed is None or committed > now + timedelta(minutes=1):
        raise ValueError("invalid commit time")
    tree = read("git/trees/" + commit["tree"]["sha"])["tree"]
    expected = next(row["sha"] for row in tree if row["path"] == "data" and row["type"] == "tree")
    if not re.fullmatch("[0-9a-f]{40}", expected):
        raise ValueError("invalid dataset identity")
    if public(now) == expected:
        return "published"
    if now - committed < timedelta(minutes=15):
        return "within_deployment_window"
    payload = read(f"actions/workflows/pages.yml/runs?branch={BRANCH}&per_page=100")
    gate = dispatch_check(payload)
    if gate["checkFailed"]:
        raise ValueError("unknown deployment state")
    if not gate["canDispatch"]:
        return "deployment_running"
    for run in payload["workflow_runs"]:
        if run.get("event") == "workflow_dispatch":
            stamp = attempt_time(run["created_at"])
            if stamp is None:
                raise ValueError("invalid deployment time")
            if now - stamp < timedelta(hours=1):
                return "recent_repair_requested"
    return "needs_publication"


def main():
    try:
        status = inspect(datetime.now(timezone.utc))
        if status == "needs_publication" and "--dry-run" not in sys.argv[1:]:
            gh("workflow", "run", "pages.yml", "--repo", REPOSITORY, "--ref", BRANCH)
            status = "requested_publication"
        print(status)
        return 0
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, IndexError, StopIteration) as exc:
        print(f"Publication could not be verified ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
