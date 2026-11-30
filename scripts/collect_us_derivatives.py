"""Poll official Cboe SPX-family daily and CFTC TFF futures-only publications."""
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from data_pipeline import DATA, atomic_json


CBOE = "https://www.cboe.com/markets/us/options/market-statistics/daily"
CFTC = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
FUTURES = {
    "sp500_futures": ("13874A", "E-mini S&P 500", {"E-MINI S&P 500", "E-MINI S&P 500 STOCK INDEX"}),
    "nasdaq100_futures": ("209742", "E-mini Nasdaq-100", {"NASDAQ MINI", "NASDAQ-100 STOCK INDEX (MINI)"}),
}
SCOPES = {"SPX + SPXW", "SPX + SPXW + SPXO"}
FIELDS = {
    "dealerNet": ("dealer_positions_long_all", "dealer_positions_short_all"),
    "assetManagerNet": ("asset_mgr_positions_long", "asset_mgr_positions_short"),
    "leveragedNet": ("lev_money_positions_long", "lev_money_positions_short"),
}
OUTPUT = DATA / "us-derivatives.json"


def report_date(value, today):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value or parsed > today:
        raise ValueError("invalid source date")
    return value


def option_point(day, scope, counts, published, today):
    report_date(day, today)
    if scope not in SCOPES or any(type(v) is not int or v < 0 for v in counts):
        raise ValueError("invalid Cboe scope or count")
    call, put, call_oi, put_oi = counts
    vol_ratio = put / call if call else None
    if not math.isfinite(published) or published < 0 or (vol_ratio is not None and abs(vol_ratio - published) > .00500000001):
        raise ValueError("Cboe published put/call ratio does not reconcile")
    return dict(date=day, scope=scope, callVolume=call, putVolume=put, callOi=call_oi, putOi=put_oi,
                volumeRatio=vol_ratio, oiRatio=put_oi/call_oi if call_oi else None, sourceVolumePcr=published)


def parse_cboe(html, today, expected=None):
    if len(html) > 2_500_000:
        raise ValueError("oversized Cboe report")
    chunks = []
    for match in re.finditer(r"<script\b[^>]*>\s*self\.__next_f\.push\((.*?)\)\s*;?\s*</script>", html, re.S | re.I):
        packet = json.loads(match[1])
        if isinstance(packet, list) and len(packet) == 2 and packet[0] == 1 and isinstance(packet[1], str):
            chunks.append(packet[1])
    found = []
    for line in "".join(chunks).splitlines():
        if '"optionsData"' not in line or not re.match(r"^[\da-fA-F]+:", line):
            continue
        row = json.loads(line.split(":", 1)[1])
        if not isinstance(row, list) or len(row) < 4 or not isinstance(row[3], dict):
            continue
        data = row[3].get("data")
        if not isinstance(data, dict) or "optionsData" not in data:
            continue
        day = report_date(data["selectedDate"], today)
        if expected and day != expected:
            raise ValueError("requested and returned Cboe dates differ")
        stats = data["optionsData"]
        if stats is None and expected:
            found.append(None)  # Validated unpublished date, including exchange holidays.
            continue
        scope, = SCOPES.intersection(stats)
        counts = []
        for name in ("VOLUME", "OPEN INTEREST"):
            entry, = (r for r in stats[scope] if r["name"] == name)
            if type(entry["total"]) is not int or entry["total"] != entry["call"] + entry["put"]:
                raise ValueError("Cboe call and put totals differ")
            counts.extend((entry["call"], entry["put"]))
        ratio, = (r["value"] for r in stats["ratios"] if r["name"] == scope + " PUT/CALL RATIO")
        if not re.fullmatch(r"\d+\.\d{2}", ratio):
            raise ValueError("invalid Cboe ratio")
        found.append(option_point(day, scope, counts, float(ratio), today))
    if not found or any(item != found[0] for item in found):
        raise ValueError("missing or conflicting Cboe publication")
    return found[0]


def fetch(session, url, params=None):
    response = session.get(url, params=params, timeout=(6, 18))
    response.raise_for_status()
    return response


def cboe_updates(session, as_of, today):
    latest = parse_cboe(fetch(session, CBOE).text, today)
    start = date.fromisoformat(as_of or latest["date"])
    end = date.fromisoformat(latest["date"])
    if end < start:
        raise ValueError("regressive Cboe report")
    rows = [latest]
    # Repair adjacent missed publications when the runner has been offline.
    for offset in range(1, (end - start).days):
        target = start + timedelta(days=offset)
        if target.weekday() < 5:
            key = target.isoformat()
            point = parse_cboe(fetch(session, CBOE, {"dt": key}).text, today, key)
            if point:
                rows.append(point)
    return rows


def parse_cftc(raw, code, names, today):
    if not isinstance(raw, list) or not raw:
        raise ValueError("empty CFTC report")
    points = {}
    for row in raw:
        if (row["cftc_contract_market_code"] != code or row["futonly_or_combined"] != "FutOnly"
            or row["market_and_exchange_names"] not in {f"{name} - CHICAGO MERCANTILE EXCHANGE" for name in names}):
            raise ValueError("CFTC contract scope differs")
        day = report_date(row["report_date_as_yyyy_mm_dd"].split("T")[0], today)
        if day in points:
            raise ValueError("duplicate CFTC report date")
        def contracts(field):
            value = row.get(field)
            if value is None or value == "":
                return None
            if not isinstance(value, str) or not re.fullmatch(r"\d+", value):
                raise ValueError("invalid CFTC count")
            return int(value)
        point = {"date": day, "openInterest": contracts("open_interest_all")}
        for name, (long_field, short_field) in FIELDS.items():
            long, short = contracts(long_field), contracts(short_field)
            point[name] = long - short if long is not None and short is not None else None
        if point["openInterest"] is None:
            raise ValueError("missing CFTC open interest")
        points[day] = point
    return list(points.values())


def cftc_updates(session, key, today, previous):
    code, _, names = FUTURES[key]
    fields = ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "futonly_or_combined",
              "market_and_exchange_names", "open_interest_all", *(f for pair in FIELDS.values() for f in pair)]
    params = {"$where": f"cftc_contract_market_code='{code}'", "$select": ",".join(fields),
              "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 530}
    if previous:
        since = date.fromisoformat(previous) - timedelta(weeks=6)
        params["$where"] += f" AND report_date_as_yyyy_mm_dd >= '{since.isoformat()}T00:00:00'"
    return parse_cftc(fetch(session, CFTC, params).json(), code, names, today)


def refresh(previous, now, session):
    stamp = now.isoformat(timespec="seconds")
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    result = {"schemaVersion": 1, "attemptedAt": stamp, "series": {}}
    for key in ("spx_options", *FUTURES):
        old = previous.get("series", {}).get(key, {})
        options = key == "spx_options"
        source = CBOE if options else requests.Request("GET", CFTC, params={"cftc_contract_market_code": FUTURES[key][0]}).prepare().url
        series = {**old, "label": "S&P 500 지수 옵션" if options else FUTURES[key][1],
                  "frequency": "daily" if options else "weekly", "sourceUrl": source,
                  "checkedAt": stamp, "asOf": old.get("asOf"), "points": old.get("points", []),
                  "lastSuccessAt": old.get("lastSuccessAt")}
        try:
            rows = cboe_updates(session, series["asOf"], today) if options else cftc_updates(session, key, today, series["asOf"])
            if series["asOf"] and max(r["date"] for r in rows) < series["asOf"]:
                raise ValueError("regressive report")
            merged = {p["date"]: p for p in [*series["points"], *rows]}
            series.update(points=[merged[k] for k in sorted(merged)], asOf=max(merged), status="current", lastSuccessAt=stamp)
            series.pop("error", None)
        except (requests.RequestException, ValueError, TypeError, IndexError, KeyError) as exc:
            series["status"] = "cached" if series["points"] else "unavailable"
            series["error"] = type(exc).__name__
        result["series"][key] = series
        print(key, series["status"], series["asOf"], len(series["points"]), series.get("error", ""))
    return result


if __name__ == "__main__":
    previous = json.loads(OUTPUT.read_bytes()) if OUTPUT.exists() else {}
    with requests.Session() as session:
        data = refresh(previous, datetime.now(timezone.utc), session)
    atomic_json(OUTPUT, data)
    raise SystemExit(int(any(s["status"] != "current" for s in data["series"].values())))
