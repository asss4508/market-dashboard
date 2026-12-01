"""Independent hourly watchdog. Run with the existing gh login; --dry-run never dispatches."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from check_refresh import attempt_time, dispatch_check


REPOSITORY = "asss4508/market-dashboard"
BRANCH = "master"
WORKFLOW = "daily-update.yml"
MAX_AGE = timedelta(hours=1)
LEDGER = Path(__file__).resolve().parents[1] / "outputs" / "hourly-recovery.sqlite3"
REQUIRED = (
    "Collect official market data",
    "Refresh US futures and options disclosures",
    "Collect verified ETF portfolios",
    "Recover missing active ETF disclosures",
    "Refresh ETF performance from issuer NAVs",
    "Build research and validate public artifacts",
    "Commit verified observations",
)


def gh(*args):
    try:
        result = subprocess.run(
            ["gh", *args], capture_output=True, timeout=30, check=False, encoding="utf-8",
            env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise RuntimeError("GitHub CLI unavailable or request timed out") from None
    if result.returncode:
        raise RuntimeError("GitHub CLI request failed; check network and existing gh login")
    return result.stdout


def get(path):
    return json.loads(gh("api", f"repos/{REPOSITORY}/{path}"))


def recent_full_job(jobs, now):
    if not isinstance(jobs, list):
        raise ValueError("invalid jobs response")
    for job in jobs:
        steps = {s["name"]: s for s in job.get("steps", [])}
        if all(steps.get(name, {}).get("conclusion") == "success" for name in REQUIRED):
            # A collector can return a partial-source failure but still publish its verified
            # observations. The final report's conclusion alone does not establish freshness.
            stamps = [attempt_time(steps[name].get("started_at")) for name in REQUIRED]
            if all(stamp is not None and now-MAX_AGE <= stamp <= now+timedelta(minutes=1) for stamp in stamps):
                return True
    return False


def decision(now, read=get):
    path = f"actions/workflows/{WORKFLOW}/runs?branch={BRANCH}&per_page=100"
    runs = read(path)
    gate = dispatch_check(runs)
    if gate["checkFailed"]:
        raise ValueError("invalid workflow status")
    if not gate["canDispatch"]:
        return "collector_active"
    # A temporarily incomplete API response is not proof that all collectors are idle.
    if not runs["workflow_runs"]:
        raise ValueError("no workflow history returned")
    for run in runs["workflow_runs"]:
        updated = attempt_time(run.get("updated_at"))
        if not updated or run.get("head_branch") != BRANCH:
            raise ValueError("invalid workflow run metadata")
        if updated < now-MAX_AGE:
            continue
        if updated > now+timedelta(minutes=1) or type(run.get("id")) is not int:
            raise ValueError("invalid workflow timestamp or identity")
        jobs = read(f"actions/runs/{run['id']}/jobs?filter=latest&per_page=100")
        if recent_full_job(jobs.get("jobs"), now):
            return "all_collectors_checked_within_hour"
    return "stale"


def reserve(path, now):
    # Commit the intention before POST. A timeout after GitHub accepts a request must
    # not cause another dispatch, even across a process restart or clock-hour boundary.
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = int(now.timestamp())
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS recovery (id INTEGER PRIMARY KEY, attempted INTEGER NOT NULL)")
        previous = conn.execute("SELECT attempted FROM recovery WHERE id = 1").fetchone()
        if previous and stamp - previous[0] < MAX_AGE.total_seconds():
            return False
        conn.execute("INSERT OR REPLACE INTO recovery VALUES (1, ?)", (stamp,))
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    try:
        status = decision(now)
        if status == "stale" and not args.dry_run:
            if reserve(LEDGER, now):
                gh("workflow", "run", WORKFLOW, "--repo", REPOSITORY, "--ref", BRANCH)
                status = "dispatched_full_collection"
            else:
                status = "local_dispatch_already_attempted_within_hour"
        print(f"{now.isoformat(timespec='seconds')} {status}")
        return 0
    except (RuntimeError, OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        print(f"Hourly recovery could not confirm completion ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
