"""Compare active ETFs' disclosed per-creation-unit positions on adjacent KRX sessions."""
import calendar
import json
import math
import re
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from data_pipeline import atomic_json


ROOT = Path(__file__).resolve().parents[1]
KOREAN_CODE = r"\d{4}[A-Z\d]\d"
ZERO = (0, 0)
# OpenFIGI v3 ID_ISIN lookup on 2026-11-30, marketSecDes=Equity and exchCode
# equal to the market on the Korean issuer's qualified ticker. Each lookup
# returned exactly one Common Stock and the composite FIGI below. Only pairs
# appearing in both formats in our issuer archives are included. For example,
# BYD returned two HK trading counters; their equivalence remains unconfirmed.
IDENTIFIER_SOURCE = "https://api.openfigi.com/v3/mapping"
VERIFIED_LISTINGS = {
    "US0079031078": ("AMD US EQUITY", "BBG000BBQCY0"),
    "US67066G1040": ("NVDA US EQUITY", "BBG000BBJQV0"),
    "US7475251036": ("QCOM US EQUITY", "BBG000CGC1X8"),
    "US88160R1014": ("TSLA US EQUITY", "BBG000N9MNX3"),
    "NL0009538784": ("NXPI US EQUITY", "BBG000BND699"),
    "IE00B8KQN827": ("ETN US EQUITY", "BBG000BJ3PD2"),
    "JP3827200001": ("5801 JP EQUITY", "BBG000BB67V6"),
    "CNE100006WS8": ("3750 HK EQUITY", "BBG01TYB8S03"),
}


def security_key(raw):
    code = " ".join(str(raw or "").upper().split())
    if re.fullmatch(KOREAN_CODE, code):
        return code
    if re.fullmatch(r"[A-Z]{2}[A-Z\d]{9}\d", code):
        # An ISIN includes a Luhn check digit. Do not merge an invalid identifier.
        digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in code)
        total = sum(sum(divmod(int(c) * (2 if i % 2 else 1), 10)) for i, c in enumerate(reversed(digits)))
        if total % 10:
            return None
        if code in VERIFIED_LISTINGS:
            return VERIFIED_LISTINGS[code][0]
        domestic = re.fullmatch(r"KR7(" + KOREAN_CODE + r")00\d", code)
        return domestic[1] if domestic else code
    market = re.fullmatch(r"([A-Z\d./-]+) ([A-Z\d]{2}) EQUITY", code)
    if market:
        if market[2] in {"KS", "KQ"} and re.fullmatch(KOREAN_CODE, market[1]):
            return market[1]
        return code
    return None


def valid_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def basket(snapshot, day):
    if not snapshot or not snapshot.get("complete"):
        return None
    rows = snapshot["holdings"]
    if snapshot["date"] != day or snapshot["totalRows"] != len(rows) or not rows:
        raise ValueError(f"Invalid ETF basket for {day}")
    result = {}
    for row in rows:
        key = security_key(row["code"]) if row["assetType"] == "security" else None
        if not key:
            continue
        if key in result:
            raise ValueError(f"Ambiguous security identifier {key} on {day}")
        quantity, weight = row.get("quantity"), row.get("weightPct")
        if any(value is not None and not valid_number(value) for value in (quantity, weight)):
            raise ValueError(f"Invalid quantity or weight for {key} on {day}")
        result[key] = (quantity, weight, row["name"])
    return result


def delta(before, after):
    if before is None or after is None:
        return None
    difference = Decimal(str(after)) - Decimal(str(before))
    return int(difference) if difference == difference.to_integral_value() else float(difference)


def prior_month(day):
    previous = day.replace(day=1) - timedelta(days=1)
    return previous.replace(day=min(day.day, calendar.monthrange(previous.year, previous.month)[1]))


def build(funds, calendar_days, load):
    funds = sorted((f for f in funds if f.get("strategy") == "액티브" and f.get("issuer")),
                   key=lambda f: f["ticker"])
    issuers = {f["ticker"]: f["issuer"] for f in funds}
    if len(issuers) != len(funds):
        raise ValueError("Duplicate active ETF ticker")
    days = sorted(set(calendar_days))
    end_index = None
    for i in range(len(days) - 1, 0, -1):
        managers = set()
        for ticker, issuer in issuers.items():
            if issuer not in managers and load(ticker, days[i]) is not None and load(ticker, days[i-1]) is not None:
                managers.add(issuer)
                if len(managers) >= 2:
                    break
        if len(managers) >= 2:
            end_index = i
            break

    end = days[end_index] if end_index is not None else None
    targets = {"day": None, "week": None, "month": None}
    if end:
        last = date.fromisoformat(end)
        targets["day"] = days[end_index-1]
        for label, cutoff in (("week", last - timedelta(days=7)), ("month", prior_month(last))):
            index = bisect_right(days, cutoff.isoformat()) - 1
            if index >= 0:
                targets[label] = days[index]
    earliest = min((start for start in targets.values() if start), default=None)
    pairs = list(zip(days, days[1:]))
    pairs = [(a, b) for a, b in pairs if earliest and earliest <= a and b <= end]
    events = defaultdict(list)
    observed = defaultdict(set)
    unknown = defaultdict(lambda: defaultdict(int))
    names = {}
    for previous, current in pairs:
        for ticker in issuers:
            old, new = load(ticker, previous), load(ticker, current)
            if old is None or new is None:
                continue
            observed[ticker].add(current)
            for code in sorted(old.keys() | new.keys()):
                a, b = old.get(code, ZERO), new.get(code, ZERO)
                change = delta(a[0], b[0])
                if change is None:
                    unknown[ticker][current] += 1
                    continue
                if not change:
                    continue
                names[code] = (new.get(code) or old[code])[2]
                events[code].append({"ticker": ticker, "from": previous, "date": current,
                    "fromQuantity": a[0], "toQuantity": b[0], "quantityChange": change,
                    "fromWeight": a[1], "toWeight": b[1], "deltaPp": delta(a[1], b[1])})

    periods = {}
    overlaps = set()
    for label, start in targets.items():
        required = {b for a, b in pairs if start and start <= a}
        coverage = [{"ticker": ticker, "issuer": issuer, "observedPairs": len(observed[ticker] & required),
                     "missingQuantityRows": sum(unknown[ticker][d] for d in required),
                     "hasEndpoints": bool(start and load(ticker, start) is not None and load(ticker, end) is not None)}
                    for ticker, issuer in issuers.items()]
        items = []
        for code, observations in events.items():
            grouped = defaultdict(list)
            for event in observations:
                if event["date"] in required:
                    grouped[event["ticker"]].append(event)
            if len({issuers[t] for t in grouped}) < 2:
                continue
            overlaps.add(code)
            movers = defaultdict(set)
            details = []
            for ticker, changes in sorted(grouped.items()):
                before, after = load(ticker, start), load(ticker, end)
                a = before.get(code, ZERO) if before is not None else (None, None)
                b = after.get(code, ZERO) if after is not None else (None, None)
                increases = sum(e["quantityChange"] > 0 for e in changes)
                decreases = len(changes) - increases
                if increases:
                    movers[issuers[ticker]].add("increase")
                if decreases:
                    movers[issuers[ticker]].add("decrease")
                details.append({"ticker": ticker, "issuer": issuers[ticker], "increases": increases,
                    "decreases": decreases, "first": changes[0]["date"], "last": changes[-1]["date"],
                    "fromQuantity": a[0], "toQuantity": b[0], "netQuantity": delta(a[0], b[0]),
                    "fromWeight": a[1], "toWeight": b[1], "deltaPp": delta(a[1], b[1])})
            groups = {"increase": [], "decrease": [], "mixed": []}
            for issuer, directions in sorted(movers.items()):
                groups[next(iter(directions)) if len(directions) == 1 else "mixed"].append(issuer)
            items.append({"code": code, "name": names[code], "managers": len(movers), **groups, "funds": details})
        periods[label] = {"from": start, "to": end, "expectedPairs": len(required), "coverage": coverage,
                          "items": sorted(items, key=lambda item: (-item["managers"], item["code"]))}
    identifiers = {ticker: {"isin": isin, "qualifiedTicker": ticker, "compositeFIGI": figi,
                            "exchangeCode": ticker.split()[1]}
                   for isin, (ticker, figi) in VERIFIED_LISTINGS.items() if ticker in overlaps}
    return {"schemaVersion": 1, "asOf": end, "periods": periods, "events": {k: events[k] for k in sorted(overlaps)},
            "verifiedIdentifiers": {"source": IDENTIFIER_SOURCE, "verifiedOn": "2026-11-30", "listings": identifiers}}


def issuer_session(funds, last_close, collected_day):
    """Accept only the immediately following weekday with two independently dated consecutive issuer disclosures."""
    if not last_close:
        return None
    candidate = date.fromisoformat(last_close) + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    if candidate.isoformat() > collected_day:
        return None
    proof = set()
    for fund in funds:
        latest, previous = fund.get("latest") or {}, fund.get("previous") or {}
        if (fund.get("strategy") == "액티브" and fund.get("issuer") and latest.get("complete") is True
                and previous.get("complete") is True and previous.get("date") == last_close
                and latest.get("date") == candidate.isoformat()):
            proof.add(fund["issuer"])
    return candidate.isoformat() if len(proof) >= 2 else None


def collect(root):
    data = root / "data"
    disclosure = json.loads((data / "etf-changes.json").read_bytes())
    funds = disclosure["etfs"]
    sessions = json.loads((data / "dashboard.json").read_bytes())["series"]["kospi_ecos"]["points"]
    paths = {}
    for fund in funds:
        if fund.get("strategy") != "액티브":
            continue
        ticker = fund["ticker"]
        if not re.fullmatch(KOREAN_CODE, ticker):
            raise ValueError("Invalid fund ticker")
        paths.update({(ticker, p.parent.name): p for p in (data / "etf-history" / ticker).glob("*/latest.json")})

    @lru_cache(maxsize=None)
    def load(ticker, day):
        path = paths.get((ticker, day))
        return basket(json.loads(path.read_bytes()), day) if path else None

    days = [p["date"] for p in sessions if valid_number(p.get("value")) and p["value"] > 0]
    kst = timezone(timedelta(hours=9))
    publication_day = min(datetime.fromisoformat(disclosure["generatedAt"]).astimezone(kst).date(),
                          datetime.now(kst).date())
    candidate = issuer_session(funds, days[-1] if days else None, publication_day.isoformat())
    if candidate:
        # The basket date may be available during the session, before ECOS
        # publishes an index close. Never use it for NAV performance windows.
        import exchange_calendars
        if exchange_calendars.get_calendar("XKRX").is_session(candidate):
            days.append(candidate)
    result = build(funds, days, load)
    result["sessionBasis"] = "issuer_disclosures" if candidate and result["asOf"] == candidate else "ecos"
    return result


if __name__ == "__main__":
    result = collect(ROOT)
    atomic_json(ROOT / "data/etf-overlap.json", result)
    print("ETF overlap:", result["asOf"], {k: len(v["items"]) for k, v in result["periods"].items()})
