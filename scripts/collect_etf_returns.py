"""Compare issuer-published per-unit NAVs on shared KRX sessions."""
import argparse
import calendar
import json
import math
import re
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import requests
import xlrd
from bs4 import BeautifulSoup

from collect_etf import FUNDS, KST, ROOT, write_json


def day(value):
    return date.fromisoformat(str(value).replace(".", "-")).isoformat()


def add_nav(rows, observed, raw):
    observed = day(observed)
    value = float(str(raw).replace(",", ""))
    if not math.isfinite(value) or value <= 0 or (observed in rows and rows[observed] != value):
        raise ValueError("invalid daily NAV")
    rows[observed] = value


def get(session, url, **params):
    result = session.get(url, params=params, timeout=(5, 25))
    result.raise_for_status()
    return result


def time_history(fund, as_of, session):
    ticker, _, _, url = FUNDS[fund]
    # The product publishes a date-filtered '기준가격(원)' table. Its default
    # view contains just one month, so explicitly request the full interval.
    html = get(session, url).content
    soup = BeautifulSoup(html, "html.parser")
    if not soup.title or f"({ticker})" not in soup.title.get_text():
        raise ValueError("TIME identity mismatch")
    listing = day(soup.select_one('input[name="navStartDate"]')["min"])
    dates = [node.parent.parent.get_text(" ", strip=True) for node in soup.find_all(string="상장일")]
    if not any(listing.replace("-", ".") in label for label in dates):
        raise ValueError("TIME listing date mismatch")
    html = get(session, url, navStartDate=listing, navEndDate=as_of.isoformat()).content
    soup = BeautifulSoup(html, "html.parser")
    if not soup.title or f"({ticker})" not in soup.title.get_text():
        raise ValueError("TIME history identity mismatch")
    table = soup.select_one("#standardPrice table")
    heads = [t.get_text(strip=True) for t in table.select("thead th")]
    if not heads or heads[0] != "일자" or heads[1] != "기준가격(원)":
        raise ValueError("TIME NAV table changed")
    nav = {}
    for tr in table.select("tbody tr"):
        cells = [td.get_text(strip=True) for td in tr.select("td")]
        if len(cells) != 6:
            raise ValueError("TIME NAV row changed")
        if day(cells[0]) >= listing and cells[1] not in {"-", "", "0", "0.00"}:
            add_nav(nav, cells[0], cells[1])
    return listing, nav


def samsung_history(fund, as_of, session):
    ticker, brand, _, page = FUNDS[fund]
    url = urlsplit(page)
    pid = parse_qs(url.query)["id"][0]
    base = f"{url.scheme}://{url.netloc}"
    path = "/api/v1/kodex/product/" if brand == "KODEX" else "/api/v1/product/etf/"
    detail = get(session, base + path + pid + ".do").json()
    product = detail["info"]["product"]
    if product["fId"] != pid or product["stkTicker"] != ticker:
        raise ValueError("Samsung identity mismatch")
    relative = urlsplit(detail["suik"]["standardExcelDownloadUrl"])
    query = parse_qs(relative.query)
    if (relative.scheme or relative.netloc or relative.path != "/excel_standar.do"
            or query.get("fId") != [pid] or len(query.get("gijunYMD", [])) != 1):
        raise ValueError("Samsung NAV download identity mismatch")
    end = day(query["gijunYMD"][0])
    response = get(session, base + relative.path, fId=pid, gijunYMD=end.replace("-", ""))
    book = xlrd.open_workbook(file_contents=response.content)
    sheet = book.sheet_by_index(0)
    if (sheet.cell_value(2, 0) != "일자" or sheet.cell_value(2, 5) != "펀드기준가격(원)"
            or sheet.cell_value(3, 5) != "기준가격"):
        raise ValueError("Samsung workbook header mismatch")
    nav = {}
    for row in range(4, sheet.nrows):
        add_nav(nav, sheet.cell_value(row, 0), sheet.cell_value(row, 5))
    # Cross-check the downloaded workbook against the independent dated
    # current table in the very same product disclosure.
    standard = detail["suik"]["standardList"][0]
    if nav.get(day(standard["EVAL_D"])) != float(standard["F_P"]):
        raise ValueError("Samsung workbook NAV mismatch")
    return day(product["listD"]), nav


def ds_history(fund, as_of, session):
    ticker, _, _, url = FUNDS[fund]
    soup = BeautifulSoup(get(session, url).content, "html.parser")
    for script in soup.select("script"):
        body = script.string or ""
        m = re.fullmatch(r"self\.__next_f\.push\((\[1,.*\])\)", body, re.S)
        if not m:
            continue
        text = json.loads(m[1])[1]
        if '"navHistory":' not in text or '"fund":' not in text:
            continue
        product = json.JSONDecoder().raw_decode(text.partition('"fund":')[2])[0]
        if product["ticker"] != ticker:
            raise ValueError("DS identity mismatch")
        nav = {}
        for row in product["navHistory"]:
            add_nav(nav, row["date"], row["nav"])
        if nav.get(day(product["latestPrice"]["date"])) != float(product["latestPrice"]["nav"]):
            raise ValueError("DS latest NAV mismatch")
        return day(product["listingDate"]), nav
    raise ValueError("DS product history missing")


def month_before(end, count):
    m = end.year * 12 + end.month - 1 - count
    year, month = m // 12, m % 12 + 1
    return date(year, month, min(end.day, calendar.monthrange(year, month)[1]))


def windows(as_of, sessions):
    end = date.fromisoformat(as_of)
    def session_at(target):
        i = bisect_right(sessions, target.isoformat())
        return sessions[i-1] if i else None
    starts = {
        "week": end - timedelta(days=7), "month": month_before(end, 1), "year": month_before(end, 12),
        "ytd": date(end.year - 1, 12, 31), "year2026": date(2025, 12, 31),
    }
    result = {key: {"start": session_at(target), "end": as_of} for key, target in starts.items()}
    result["year2026"]["end"] = session_at(min(end, date(2026, 12, 31))) if end.year >= 2026 else None
    result["inception"] = {"start": None, "end": as_of}
    return result


def metrics(anchors, listing, nav, suspect_dates=()):
    result = {}
    for key, window in anchors.items():
        start = listing if key == "inception" else window["start"]
        end = window["end"]
        reason = None
        if not listing and key == "inception":
            reason = "missing_listing"
        elif listing and start and listing > start:
            reason = "not_listed"
        elif start not in nav or end not in nav or end < start:
            reason = "missing_nav"
        elif any(start < d <= end for d in suspect_dates):
            reason = "nav_break"
        result[key] = {"value": None if reason else round((nav[end] / nav[start] - 1) * 100, 6),
                       "start": start, "end": end, "reason": reason}
    return result


def discontinuities(nav, sessions):
    # Large one-session unit-value jumps (e.g. a unit split) require checking
    # corporate actions. Withhold overlapping horizons until resolved.
    return [after for before, after in zip(sessions, sessions[1:]) if before in nav and after in nav
            and not 0.60 < nav[after] / nav[before] < 1.65]


def snapshots(sessions, fetched, errors, prior, universe=FUNDS):
    candidates = sessions[-3:]
    results = {d: {"asOf": d, "windows": windows(d, sessions), "funds": {}, "coverage": 0} for d in candidates}
    old_snapshots = [prior, *prior.get("alternateDates", {}).values()]
    for fund, (ticker, _, issuer, url) in universe.items():
        listing, nav = fetched.get(fund, (None, {}))
        suspect_dates = discontinuities(nav, sessions)
        valid_dates = [d for d in sessions if d in nav]
        previous_rows = {row["asOf"]: row for old in old_snapshots
                         if (row := old.get("funds", {}).get(ticker)) and row.get("asOf")}
        for as_of, result in results.items():
            last_index = bisect_right(valid_dates, as_of) - 1
            last = valid_dates[last_index] if last_index >= 0 else None
            cached_date = max((d for d in previous_rows if d <= as_of), default=None)
            if cached_date and (fund in errors or not last or cached_date > last):
                row = {**previous_rows[cached_date], "status": "cached",
                       "error": errors.get(fund, "older_disclosure")}
            else:
                row = {"sourceName": issuer, "sourceUrl": url, "asOf": last, "listingDate": listing,
                       "status": "current" if last == as_of else "delayed" if last else "unavailable",
                       "periods": metrics(windows(last or as_of, sessions), listing, nav, suspect_dates)}
                if fund in errors:
                    row["error"] = errors[fund]
                    for period in row["periods"].values():
                        period["reason"] = "source_error"
            result["funds"][ticker] = row
            result["coverage"] += int(row["asOf"] == as_of)
    chosen = max(results, key=lambda d: (results[d]["coverage"], d))
    return {**results.pop(chosen), "alternateDates": results}


def fetch_fund(fund, end, reuse):
    ticker, brand, _, _ = FUNDS[fund]
    cache = ROOT / "outputs" / "etf-return-nav" / end.isoformat() / (ticker + ".json")
    if reuse and cache.exists():
        cached = json.loads(cache.read_bytes())
        return cached["listingDate"], cached["nav"]
    handler = {"TIME": time_history, "KoAct": samsung_history, "KODEX": samsung_history, "DS": ds_history}.get(brand)
    if handler is None:
        from etf_returns_other import collect_other
        handler = collect_other
    with requests.Session() as session:
        listing, raw = handler(fund, end, session)
    nav = {}
    for d, value in raw.items():
        if d <= end.isoformat() and (not listing or d >= listing):
            add_nav(nav, d, value)
    if not nav:
        raise ValueError("no eligible NAV")
    write_json(cache, {"listingDate": listing, "nav": nav})
    return listing, nav


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-cache", action="store_true", help="reuse same-session locally verified observations")
    parser.add_argument("--prefetch", nargs="+", help="cache these issuer brands locally without changing public data")
    args = parser.parse_args()
    dashboard = json.loads((ROOT / "data/dashboard.json").read_bytes())
    sessions = sorted(p["date"] for p in dashboard["series"]["kospi_ecos"]["points"])
    end = date.fromisoformat(sessions[-1])
    output = ROOT / "data/etf-returns.json"
    prior = json.loads(output.read_bytes()) if output.exists() else {}
    fetched, errors = {}, {}
    targets = [f for f in FUNDS if not args.prefetch or FUNDS[f][1] in args.prefetch]
    def run(fund):
        try:
            return fund, fetch_fund(fund, end, args.reuse_cache), None
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, requests.RequestException, xlrd.XLRDError) as exc:
            code = f"http_{exc.response.status_code}" if isinstance(exc, requests.HTTPError) and exc.response is not None else type(exc).__name__
            return fund, None, code
    with ThreadPoolExecutor(max_workers=4) as executor:
        for fund, data, error in executor.map(run, targets):
            if error:
                errors[fund] = error
                print(f"{fund}: {error}", flush=True)
            else:
                fetched[fund] = data
    if args.prefetch:
        print(f"Cached {len(fetched)}/{len(targets)} product histories.")
        return int(bool(errors))
    data = snapshots(sessions, fetched, errors, prior)
    write_json(output, {"schemaVersion": 1, "basis": "nav_change",
                        "basisLabel": "분배금을 더하지 않은 1좌당 기준가격(NAV) 등락률",
                        "generatedAt": datetime.now(KST).isoformat(timespec="seconds"),
                        "marketSession": sessions[-1], **data})
    print(f"Official NAV {data['asOf']}, current {data['coverage']}/{len(FUNDS)}, source errors {len(errors)}")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
