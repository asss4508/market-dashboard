"""Backfill verified active ETF creation baskets on observed Korean market sessions."""
import argparse
import calendar
import json
import threading
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import requests

import etf_sol
from collect_etf import (ADAPTERS, FUNDS, KST, PRODUCTS, ROOT, InvalidBasket, Reader, archive,
                         diagnostic, holding, koact, snapshot, write_json)


def preferred_sessions(calendar_days, end, count=None):
    days = sorted({d for d in calendar_days if d <= end})
    if not days:
        return []
    latest = days[-1]
    month = latest.month - 1 or 12
    year = latest.year - int(month == 12)
    prior_month = date(year, month, min(latest.day, calendar.monthrange(year, month)[1]))
    month_idx = max(0, bisect_right(days, prior_month) - 1)
    week_idx = max(0, bisect_right(days, latest - timedelta(days=7)) - 1)
    start = max(0, len(days) - count) if count else max(0, month_idx - 1)
    anchors = [latest, days[max(0, len(days) - 2)], days[week_idx], days[month_idx], days[start]]
    return list(dict.fromkeys(d for d in [*anchors, *reversed(days[start:])] if d >= days[start]))


def collect_dated(reader, fund, day, at):
    brand = FUNDS[fund][1]
    if brand == "SOL":
        return etf_sol.collect(reader, fund, day, at, holding, snapshot)
    if brand in {"KoAct", "KODEX"}:
        return koact(reader, day, at, fund)
    if brand == "TIME":
        return ADAPTERS["time"](reader, day, at, fund)
    if brand == "DS":
        return ds_dated(reader, fund, day, at)
    return ADAPTERS[fund](reader, day, at)


def ds_dated(reader, fund, day, at):
    ticker = FUNDS[fund][0]
    payload = json.loads(reader.get(fund, day, f"https://dsetf.com/api/etf/{ticker}/holdings-by-date",
                                    {"date": day.isoformat()}))
    if not payload or payload.get("date") != day.isoformat() or not payload.get("items"):
        return None
    items = payload["items"]
    rows = [holding(r["ticker"], r["name"], r["quantity"], r["marketValue"], r["weightPct"]) for r in items]
    return snapshot(day, rows, len(items), at)


def validated_archive(path, day):
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_bytes())
        if data.get("complete") is not True or data.get("date") != day.isoformat():
            return False
        checked = snapshot(day, data["holdings"], data["totalRows"], data["collectedAt"])
        return checked["revisionHash"] == data.get("revisionHash")
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


class Backfill:
    def __init__(self, root, at):
        self.root = root
        self.at = at
        self.local = threading.local()
        self.lock = threading.Lock()
        self.blocked = {}
        self.domains = {brand: threading.Semaphore(3) for _, brand, _, _ in FUNDS.values()}

    def one(self, pair):
        fund, day = pair
        ticker, brand, _, _ = FUNDS[fund]
        directory = self.root / "data" / "etf-history" / ticker
        path = directory / day.isoformat() / "latest.json"
        if path.is_file():
            if validated_archive(path, day):
                return "stored", None
            return "failed", {"id": fund, "date": day.isoformat(), "code": "archive_integrity"}
        with self.domains[brand]:
            with self.lock:
                if brand in self.blocked:
                    return "source_paused", None
            if not hasattr(self.local, "readers"):
                self.local.readers = {}
            if brand not in self.local.readers:
                self.local.readers[brand] = Reader(self.root / "outputs" / "raw" / "backfill" / brand)
            reader = self.local.readers[brand]
            try:
                result = collect_dated(reader, fund, day, self.at)
                if result is None:
                    return "no_verified_basket", None
                if not result["complete"] or result["date"] != day.isoformat():
                    raise InvalidBasket("issuer date cross-check failed")
                archive(directory, result)
                return "added", None
            except (requests.RequestException, ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
                detail = diagnostic(fund, day, reader, exc)
                if isinstance(exc, requests.RequestException):
                    # Do not keep querying other dates on an unavailable origin.
                    with self.lock:
                        self.blocked[brand] = detail["code"]
                return "failed", detail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, help="cap at this date; only observed KRX sessions are used")
    parser.add_argument("--sessions", type=int, help="limit routine catch-up to this many recent sessions")
    parser.add_argument("--brand", choices=sorted({item[1] for item in FUNDS.values()}), help="limit source repair to one ETF brand")
    args = parser.parse_args()
    if args.sessions is not None and args.sessions < 1:
        parser.error("--sessions must be positive")
    now = datetime.now(KST)
    dashboard = json.loads((ROOT / "data/dashboard.json").read_bytes())
    market = [date.fromisoformat(p["date"]) for p in dashboard["series"]["kospi_ecos"]["points"]]
    days = preferred_sessions(market, min(args.as_of or now.date(), now.date()), args.sessions)
    if not days:
        raise ValueError("no eligible market sessions")
    dates = json.loads((ROOT / "data/etf-returns.json").read_bytes())["funds"]
    candidates = [f for f in FUNDS if f != "midas" and PRODUCTS.get(f, {}).get("strategy", "액티브") == "액티브"
                  and (not args.brand or FUNDS[f][1] == args.brand)]
    backfill = Backfill(ROOT, now.isoformat(timespec="seconds"))
    totals, errors = Counter(), []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for d in days:
            pairs = [(f, d) for f in candidates if (dates.get(FUNDS[f][0], {}).get("listingDate") or "") <= d.isoformat()]
            counts = Counter()
            for state, error in pool.map(backfill.one, pairs):
                counts[state] += 1
                if error:
                    errors.append(error)
            totals.update(counts)
            print(d, dict(counts), flush=True)
    report = {"collectedAt": backfill.at, "dates": [d.isoformat() for d in days], "counts": totals,
              "excluded": {"midas": "link_only"}, "paused": backfill.blocked, "errors": errors}
    suffix = "-" + args.brand if args.brand else ""
    write_json(ROOT / "outputs" / ("etf-backfill-status" + suffix + ".json"), report)
    print(dict(totals), flush=True)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
