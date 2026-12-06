"""Refresh missing public ETF disclosures in a disposable clone of the deployed repository."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import exchange_calendars


REPO = "https://github.com/asss4508/market-dashboard.git"
BRANCH = "master"
ROOT = Path(__file__).resolve().parents[1]
SUMMARIES = ("etf-changes", "etf-returns", "etf-overlap")
RESEARCH_FILES = ("etf-intelligence", "etf-capital", "etf-signal-study")
KST = timezone(timedelta(hours=9))
HISTORY = re.compile(r"data/etf-history/([0-9]{4}[0-9A-Z][0-9])/(\d{4}-\d\d-\d\d)/(latest|[a-f0-9]{64})\.json")


def command(args, workdir, env, timeout=120, allowed=(0,), capture=False):
    result = subprocess.run(args, cwd=workdir, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode not in allowed:
        # Collector HTTP diagnostics can contain URLs. Avoid persisting command output.
        raise RuntimeError(f"{Path(args[0]).name} {Path(args[1]).name} returned {result.returncode}")
    return result.stdout.decode("utf-8") if capture else result.returncode


def read_summary(repo):
    data = {key: json.loads((repo / "data" / (key + ".json")).read_bytes()) for key in SUMMARIES}
    capital = repo / "data/etf-capital.json"
    if capital.is_file():
        data["capitalFunds"] = json.loads(capital.read_bytes())["funds"]
    return data


def windows(data):
    return {data["asOf"]: data, **data.get("alternateDates", {})}


def needs_repair(data, last_session, today):
    baskets, returns = data["etf-changes"], data["etf-returns"]
    if baskets["errors"] or any(f.get("error") for f in returns["funds"].values()):
        return True
    if any(f["asOf"] and f["asOf"] < last_session for f in data.get("capitalFunds", {}).values()):
        return True
    tracked = [f for f in baskets["etfs"] if f["status"] != "link_only"]
    current = max(((f["latest"] or {}).get("date", "") for f in tracked), default="")
    if any((f["latest"] or {}).get("date", "") < last_session for f in tracked):
        return True
    reference = windows(returns).get(last_session)
    eligible_nav = sum((f.get("listingDate") or "") <= last_session for f in returns["funds"].values())
    return (not reference or reference["coverage"] < eligible_nav or
            (current < today.isoformat() and exchange_calendars.get_calendar("XKRX").is_session(today.isoformat())))


def improvement(before, after, new_paths):
    old_baskets = {f["ticker"]: f for f in before["etf-changes"]["etfs"]}
    new_baskets = {f["ticker"]: f for f in after["etf-changes"]["etfs"]}
    if old_baskets.keys() != new_baskets.keys():
        raise ValueError("ETF portfolio universe changed")
    meaningful = False
    for ticker, old in old_baskets.items():
        new = new_baskets[ticker]
        a, b = (old.get("latest") or {}).get("date", ""), (new.get("latest") or {}).get("date", "")
        if b < a or (old.get("comparison") and not new.get("comparison")):
            raise ValueError("Portfolio date or comparison coverage regressed")
        meaningful |= b > a or bool(new.get("comparison") and not old.get("comparison"))
    old_nav, new_nav = before["etf-returns"], after["etf-returns"]
    if new_nav["marketSession"] < old_nav["marketSession"] or new_nav["asOf"] < old_nav["asOf"]:
        raise ValueError("NAV session regressed")
    old_windows, new_windows = windows(old_nav), windows(new_nav)
    if old_nav["funds"].keys() != new_nav["funds"].keys():
        raise ValueError("ETF NAV universe changed")
    for ticker in old_nav["funds"]:
        previous = max((w["funds"][ticker].get("asOf") or "") for w in old_windows.values())
        current = max((w["funds"][ticker].get("asOf") or "") for w in new_windows.values())
        if current < previous:
            raise ValueError("Latest verified issuer NAV regressed")
        meaningful |= current > previous
    for d in old_windows.keys() & new_windows.keys():
        for ticker, old in old_windows[d]["funds"].items():
            new = new_windows[d]["funds"][ticker]
            a, b = old.get("asOf") or "", new.get("asOf") or ""
            if b < a:
                raise ValueError("Issuer NAV date regressed")
            if a == b:
                prior = {k for k, p in old["periods"].items() if p["value"] is not None}
                observed = {k for k, p in new["periods"].items() if p["value"] is not None}
                if prior - observed:
                    raise ValueError("Verified NAV window removed")
                meaningful |= bool(observed - prior)
            meaningful |= b > a
    meaningful |= new_nav["marketSession"] > old_nav["marketSession"] and new_windows[new_nav["marketSession"]]["coverage"] > 0
    old_overlap = before["etf-overlap"]["asOf"] or ""
    new_overlap = after["etf-overlap"]["asOf"] or ""
    if new_overlap < old_overlap:
        raise ValueError("Overlap publication date regressed")
    for key, period in before["etf-overlap"]["periods"].items():
        next_period = after["etf-overlap"]["periods"][key]
        if (period["from"], period["to"]) != (next_period["from"], next_period["to"]):
            continue
        rows = {r["ticker"]: r for r in next_period["coverage"]}
        for old in period["coverage"]:
            new = rows[old["ticker"]]
            if new["observedPairs"] < old["observedPairs"] or (old["hasEndpoints"] and not new["hasEndpoints"]):
                raise ValueError("Overlap history coverage regressed")
            meaningful |= new["observedPairs"] > old["observedPairs"] or bool(new["hasEndpoints"] and not old["hasEndpoints"])
    for ticker, fund in after.get("capitalFunds", {}).items():
        prior = before.get("capitalFunds", {}).get(ticker, {})
        if (fund["asOf"] or "") < (prior.get("asOf") or ""):
            raise ValueError("Capital observation date regressed")
        prior_rows = {r["date"]: r for r in prior.get("history", [])}
        for row in fund["history"]:
            old = prior_rows.get(row["date"], {})
            meaningful |= any(row.get(k) is not None and old.get(k) is None
                              for k in ("aumKrw", "navKrw", "listedUnits", "impliedUnits", "netCreationKrw"))
        meaningful |= bool(fund.get("benchmark") and fund["benchmark"] != prior.get("benchmark"))
    return meaningful or new_overlap > old_overlap or any(HISTORY.fullmatch(path) for path in new_paths)


def approved_paths(repo, paths, tickers):
    names = {"data/" + k + ".json" for k in (*SUMMARIES, *RESEARCH_FILES)}
    for path in paths:
        full = repo / path
        if not full.is_file() or full.is_symlink() or not full.resolve().is_relative_to((repo / "data").resolve()):
            raise ValueError("Unexpected file or deletion")
        if path in names:
            continue
        match = HISTORY.fullmatch(path)
        if not match or match[1] not in tickers:
            raise ValueError("Non-public or unexpected output")
        row = json.loads(full.read_bytes())
        if (set(row) != {"date","collectedAt","complete","totalRows","revisionHash","holdings"}
                or row["complete"] is not True or row["date"] != match[2] or not row["holdings"]
                or len(row["holdings"]) != row["totalRows"]):
            raise ValueError("Invalid basket archive")
        keys = {"code","name","quantity","marketValue","weightPct","assetType"}
        if any(set(item) != keys for item in row["holdings"]):
            raise ValueError("Unexpected data in holdings")
        digest = hashlib.sha256(json.dumps(row["holdings"], sort_keys=True, ensure_ascii=False,
                                          separators=(",", ":")).encode()).hexdigest()
        if digest != row["revisionHash"] or match[3] not in {"latest", digest}:
            raise ValueError("Basket hash mismatch")


def repair(repo, dry_run):
    git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}
    command(["git", "clone", "--quiet", "--depth", "1", "--single-branch", "--branch", BRANCH, REPO, "."], repo, git_env, 180)
    before = read_summary(repo)
    dashboard = json.loads((repo / "data/dashboard.json").read_bytes())
    last_session = dashboard["series"]["kospi_ecos"]["asOf"]
    if not needs_repair(before, last_session, datetime.now(KST).date()):
        print("Verified issuer publications already current; no retry required.")
        return
    runtime_keys = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME",
                    "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
                    "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
    runtime = {k: v for k, v in os.environ.items() if k.upper() in runtime_keys}
    runtime["PYTHONUTF8"] = "1"
    # Run locally installed, reviewed collector code. The network checkout is
    # the input dataset and Git destination only.
    with TemporaryDirectory(prefix=".installed-etf-code-", dir=repo) as code_dir:
        for path in (ROOT / "scripts").iterdir():
            if path.is_file() and not path.is_symlink() and path.suffix in {".py", ".json"}:
                shutil.copyfile(path, Path(code_dir) / path.name)
        collect_disclosures(repo, Path(code_dir), runtime)
    publish(repo, before, dry_run, git_env)


def collect_disclosures(repo, code_dir, runtime):
    for script, args, partial_output in [
        ("collect_etf.py", [], "data/etf-changes.json"),
        ("backfill_etf_baskets.py", ["--sessions", "3"], "outputs/etf-backfill-status.json"),
        ("collect_etf_returns.py", [], "data/etf-returns.json"),
        ("build_etf_overlap.py", [], None), ("build_etf_intelligence.py", [], None),
        ("collect_etf_capital.py", [], "data/etf-capital.json"),
        ("etf_signal_study.py", [], "data/etf-signal-study.json"), ("verify_data.py", [], None),
    ]:
        artifact = repo / partial_output if partial_output else None
        before_stat = artifact.stat().st_mtime_ns if artifact and artifact.exists() else None
        code = command([sys.executable, str(code_dir / script), *args], code_dir, runtime, 480, (0, 1) if artifact else (0,))
        if code and before_stat and script in {"collect_etf_capital.py", "etf_signal_study.py"} and artifact.is_file() and artifact.stat().st_mtime_ns == before_stat:
            print(f"{script}: source refresh failed; verifying the previously published artifact.", flush=True)
            continue
        if artifact and (not artifact.is_file() or artifact.stat().st_mtime_ns == before_stat):
            raise RuntimeError(f"{script} stopped before writing its validated output")
        print(f"{script}: exit {code}", flush=True)
        if code and partial_output == "outputs/etf-backfill-status.json":
            report = json.loads(artifact.read_bytes())
            print(f"Backfill {report['counts'].get('failed', 0)} failed, "
                  f"{report['counts'].get('added', 0)} added.", flush=True)


def publish(repo, before, dry_run, git_env):
    after = read_summary(repo)
    def output(args):
        return command(["git", *args], repo, git_env, capture=True)
    changed = output(["diff", "--name-only", "-z", "--"]).split("\0")
    added = output(["ls-files", "--others", "--exclude-standard", "-z"]).split("\0")
    paths = sorted(set(changed + added) - {""})
    approved_paths(repo, paths, {f["ticker"] for f in after["etf-changes"]["etfs"]})
    if not improvement(before, after, paths):
        print("No new verified ETF observations; skipped publication.")
        return
    if dry_run:
        print(f"Dry run: {len(paths)} validated public ETF files eligible for publication.")
        return
    remote_head = output(["ls-remote", "--exit-code", REPO, "refs/heads/" + BRANCH]).split()[0]
    if output(["rev-parse", "HEAD"]).strip() != remote_head:
        print("Origin advanced while collecting; deferred to next run.")
        return
    for i in range(0, len(paths), 64):
        command(["git", "add", "--", *paths[i:i+64]], repo, git_env)
    command(["git", "-c", "user.name=ETF disclosure updater", "-c", "user.email=etf-updater@users.noreply.github.com",
             "commit", "-qm", "chore: recover verified public ETF disclosures"], repo, git_env)
    # A normal fast-forward push is the race check if another run published after ls-remote.
    command(["git", "push", "--quiet", "origin", "HEAD:refs/heads/" + BRANCH], repo, git_env, 120)
    print(f"Published {len(paths)} validated public ETF files.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="verify reachability and data without pushing")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="market-etf-disclosures-") as folder:
        repair(Path(folder), args.dry_run)
