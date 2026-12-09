"""Summarize verified ETF baskets on Korean exchange sessions for the ETF dashboard."""
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from statistics import median

from build_etf_overlap import basket, delta, issuer_session, security_key, valid_number
from data_pipeline import KST, atomic_json


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = (1, 5, 20, 60)
ABSENT = (0, 0, "")


def available_at(left, right):
    stamps = []
    for value in (left, right):
        if not value:
            return None
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is None:
            return None
        stamps.append(instant.astimezone(KST))
    return max(stamps).isoformat(timespec="seconds")


def possible_unit_change(before, after):
    """Near-uniform mechanical scaling is ambiguous without the issuer's dated CU size."""
    common = before.keys() & after.keys()
    if len(common) < 5 or len(common) < .9 * max(len(before), len(after)):
        return False
    ratios = [after[k][0] / before[k][0] for k in common
              if before[k][0] is not None and before[k][0] > 0 and after[k][0] is not None and after[k][0] > 0]
    if len(ratios) < .9 * len(common):
        return False
    center = median(ratios)
    return (center <= .75 or center >= 1.5) and sum(
        abs(ratio / center - 1) <= .01 for ratio in ratios) >= .9 * len(ratios)


def pair_votes(funds, start, end, load, blocked, events=None):
    """Count each issuer once; opposite ETF positions form one mixed participant."""
    issuers = set()
    changes = defaultdict(lambda: defaultdict(set))
    unknown = defaultdict(set)
    present = set()
    comparable_tickers = []
    comparable = total = 0
    for fund in funds:
        ticker, issuer = fund["ticker"], fund["issuer"]
        before, after = load(ticker, start), load(ticker, end)
        if before is None or after is None:
            continue
        total += 1
        if any(start < d <= end for d in blocked[ticker]):
            continue
        active = fund.get("strategy") == "액티브"
        if active:
            issuers.add(issuer)
            comparable += 1
            comparable_tickers.append(ticker)
        left, left_time = before
        right, right_time = after
        stamp = available_at(left_time, right_time) if events is not None else None
        for code in left.keys() | right.keys():
            a, b = left.get(code, ABSENT), right.get(code, ABSENT)
            if active:
                present.add(code)
            quantity = delta(a[0], b[0])
            membership = code not in left or code not in right
            if quantity is None:
                if active:
                    unknown[code].add(issuer)
            if not quantity and not membership:
                continue
            if active and quantity:
                changes[code][issuer].add(1 if quantity > 0 else -1)
            if events is not None:
                kind = ("entry" if code not in left else "exit" if code not in right else
                        "increase" if quantity > 0 else "decrease")
                events[code].append({"date": end, "from": start, "ticker": ticker, "kind": kind,
                    "previousQuantity": a[0], "newQuantity": b[0], "quantityChange": quantity,
                    "previousWeight": a[1], "newWeight": b[1], "deltaPp": delta(a[1], b[1]), "availableAt": stamp})
    status = {"from": start, "to": end, "comparableFunds": comparable, "tickers": sorted(comparable_tickers),
              "observableIssuers": len(issuers)}
    return status, total, issuers, changes, unknown, present


def summarize(issuers, moves, unknown, tracked_active):
    observed = issuers - unknown
    if not observed:
        return None
    inc, dec, mixed = [], [], []
    for issuer in sorted(moves.keys() & observed):
        signs = moves[issuer]
        (mixed if len(signs) > 1 else inc if 1 in signs else dec).append(issuer)
    net, count = len(inc) - len(dec), len(inc) + len(dec) + len(mixed)
    return {"inc": inc, "dec": dec, "mixed": mixed, "participants": count, "observed": len(observed),
            "net": net, "score": round(100 * net / tracked_active, 2) if count else None}


def persistence(windows):
    if any(windows[k] is None for k in ("1", "5", "20")):
        return "관측 부족"
    d, w, m = (windows[k]["net"] for k in ("1", "5", "20"))
    if w > 0 and m < 0:
        return "축소 → 증가 전환"
    if w < 0 and m > 0:
        return "증가 → 축소 전환"
    if d > 0 and w > 0 and m > 0:
        return "지속 증가"
    if d < 0 and w < 0 and m < 0:
        return "지속 축소"
    if d < 0 and w > 0 and m > 0:
        return "단기 감소"
    if d > 0 and not w and not m:
        return "신규 관심"
    if not d and w > 0 and m > 0:
        return "증가 둔화"
    if any(windows[k]["participants"] for k in ("1", "5", "20")):
        return "방향 혼조"
    return "조정 없음"


def prior_weight_changes(stocks, reference_days, as_of):
    """Use only earlier observed changes from the same ETF, available by the report date."""
    samples, seen_days = defaultdict(list), defaultdict(set)
    for stock in stocks.values():
        for event in stock["events"]:
            magnitude, at = event["deltaPp"], event["availableAt"]
            if (event["date"] not in reference_days or not at or at[:10] > as_of or
                    not event["quantityChange"] or magnitude is None or abs(magnitude) < .01):
                continue
            samples[event["ticker"]].append(abs(magnitude))
            seen_days[event["ticker"]].add(event["date"])
    return {t: (sorted(v), len(seen_days[t])) for t, v in samples.items() if len(v) >= 30 and len(seen_days[t]) >= 5}


def daily_signals(stocks, funds, days, raw):
    end = days[-1]
    history = prior_weight_changes(stocks, set(days[-21:-1]), end)
    active = {f["ticker"]: f["issuer"] for f in funds if f.get("strategy") == "액티브"}
    ranked = []
    for code, stock in stocks.items():
        day = stock["windows"]["1"]
        if not day or not day["participants"]:
            continue
        moves = [e for e in stock["events"] if e["date"] == end and e["quantityChange"] and e["ticker"] in active
                 and (e["ticker"], code) in raw and (active[e["ticker"]] in day["inc"] + day["dec"] + day["mixed"])]
        if not moves:
            continue
        sign = day["net"]
        aligned = [e for e in moves if not sign or sign * e["quantityChange"] > 0]
        if not aligned:
            continue
        lead = min(aligned, key=lambda e: (-abs(e["deltaPp"] or 0), e["ticker"]))
        magnitude = abs(lead["deltaPp"] or 0)
        sample, sample_days = history.get(lead["ticker"], ([], 0))
        percentile = None
        if sample and lead["deltaPp"] is not None:
            percentile = 50 * (bisect_left(sample, magnitude) + bisect_right(sample, magnitude)) / len(sample)
        agreement = max(len(day["inc"]), len(day["dec"])) >= 2 and abs(sign) >= 2
        turn = (stock["pattern"] == "축소 → 증가 전환" and sign > 0 or
                stock["pattern"] == "증가 → 축소 전환" and sign < 0)
        new = any(e["kind"] in {"entry", "exit"} for e in aligned)
        persistent = stock["pattern"] in {"지속 증가", "지속 축소"}
        tier, reason = (0, "복수 운용사 방향 전환") if agreement and turn else (
            (1, "복수 운용사 같은 방향 조정") if agreement else (2, "5·20거래일 방향 전환") if turn else
            (3, "이례적 비중 조정") if percentile is not None and percentile >= 95 else
            (4, "신규 편입·편출") if new else (5, "1·5·20거래일 방향 지속") if persistent else
            (6, "수량 변동 동반 비중 변화"))
        key = (tier, -abs(sign), -magnitude, code)
        ranked.append((key, {"code": code, "reason": reason, "ticker": lead["ticker"], "kind": lead["kind"],
                             "changePp": lead["deltaPp"], "magnitudePercentile": round(percentile, 1) if percentile is not None else None,
                             "referenceEvents": len(sample), "referenceSessions": sample_days}))
    ordered = sorted(ranked, key=lambda row: row[0])
    return [dict(signal, priority=i) for i, (_, signal) in enumerate(ordered[:15], 1)]


def build(funds, sessions, end, load, raw):
    days = [d for d in sorted(set(sessions)) if end and d <= end][-61:]
    tracked_active = len({f["issuer"] for f in funds if f.get("strategy") == "액티브"})
    prefix = {"schemaVersion": 1, "asOf": end, "sessions": days, "signals": [], "stocks": {}, "periods": {},
              "coverage": {"trackedFunds": len(funds), "trackedIssuers": len({f["issuer"] for f in funds}),
              "trackedActiveIssuers": tracked_active, "rawChanges": len(raw), "comparableFunds": 0,
              "activeComparableFunds": 0, "observableIssuers": 0}}
    if not end or not days:
        return prefix
    names, holders = {}, defaultdict(list)
    blocked, events, trends = defaultdict(set), defaultdict(list), defaultdict(list)
    fundcodes = [f["ticker"] for f in funds]
    for day in days:
        for ticker in fundcodes:
            snap = load(ticker, day)
            if snap is None:
                continue
            for code, (quantity, weight, name) in snap[0].items():
                names[code] = name or names.get(code, code)
                if day == end:
                    holders[code].append({"ticker": ticker, "weight": weight, "quantity": quantity})
    for start, to in zip(days, days[1:]):
        for ticker in fundcodes:
            a, b = load(ticker, start), load(ticker, to)
            if a and b and possible_unit_change(a[0], b[0]):
                blocked[ticker].add(to)
        _, _, issuers, changes, unknown, present = pair_votes(funds, start, to, load, blocked, events)
        for code in present:
            vote = summarize(issuers, changes.get(code, {}), unknown.get(code, set()), tracked_active)
            if vote:
                trends[code].append({"date": to, "inc": len(vote["inc"]), "dec": len(vote["dec"]),
                                     "mixed": len(vote["mixed"]), "observed": vote["observed"]})
    windows = defaultdict(dict)
    cohorts = defaultdict(dict)
    for n in WINDOWS:
        k = str(n)
        if len(days) <= n:
            prefix["periods"][k] = {"from": None, "to": end, "observableIssuers": 0, "comparableFunds": 0, "tickers": []}
            for code in names:
                windows[code][k] = None
            continue
        status, total, issuers, changes, unknown, _ = pair_votes(funds, days[-1-n], end, load, blocked)
        prefix["periods"][k] = status
        for code in names:
            missing = unknown.get(code, set())
            windows[code][k] = summarize(issuers, changes.get(code, {}), missing, tracked_active)
            if n <= 20:
                cohorts[code][k] = frozenset(status["tickers"]), frozenset(missing)
        if n == 1:
            prefix["coverage"].update(comparableFunds=total, activeComparableFunds=status["comparableFunds"],
                                      observableIssuers=status["observableIssuers"])
    stocks = {code: {"name": name, "windows": windows[code],
                     "pattern": "비교 표본 상이" if len(set(cohorts[code].values())) > 1 else persistence(windows[code]),
                     "holders": holders[code], "events": events[code], "trend": trends[code]}
              for code, name in sorted(names.items())}
    prefix["stocks"] = stocks
    prefix["signals"] = daily_signals(stocks, funds, days, raw)
    prefix["suspectedUnitChanges"] = {ticker: sorted(dates) for ticker, dates in blocked.items() if dates}
    return prefix


def collect(root):
    data = root / "data"
    disclosure = json.loads((data / "etf-changes.json").read_bytes())
    funds = disclosure["etfs"]
    closes = json.loads((data / "dashboard.json").read_bytes())["series"]["kospi_ecos"]["points"]
    days = [p["date"] for p in closes if valid_number(p.get("value")) and p["value"] > 0]
    cutoff = min(datetime.now(KST).date(), datetime.fromisoformat(disclosure["generatedAt"]).astimezone(KST).date())
    candidate = issuer_session(funds, days[-1] if days else None, cutoff.isoformat())
    if candidate:
        import exchange_calendars
        if exchange_calendars.get_calendar("XKRX").is_session(candidate):
            days.append(candidate)
    paths, inline, aliases = {}, {}, {}
    for fund in funds:
        ticker = fund["ticker"]
        for path in (data / "etf-history" / ticker).glob("*/latest.json"):
            paths[ticker, path.parent.name] = path
        for which in ("latest", "previous"):
            snap = fund.get(which)
            if snap and snap.get("complete"):
                inline[ticker, snap["date"]] = snap
                for holding in snap["holdings"]:
                    if holding["assetType"] == "security":
                        raw_code = holding["code"]
                        key = security_key(raw_code)
                        if key and key != raw_code:
                            aliases[raw_code] = key
    available = {day for ticker, day in (paths.keys() | inline.keys())}
    end = next((d for d in reversed(days) if d in available and d <= cutoff.isoformat()), None)
    days = []
    if end:
        # Missing ECOS quotes or missing all baskets for a session must not
        # compress the horizon or turn a multi-session change into a daily event.
        import exchange_calendars
        calendar = exchange_calendars.get_calendar("XKRX")
        days = calendar.sessions_in_range(min(available), end).strftime("%Y-%m-%d").tolist()

    @lru_cache(maxsize=None)
    def load(ticker, day):
        key = ticker, day
        snap = inline.get(key)
        if not snap and key in paths:
            snap = json.loads(paths[key].read_bytes())
        positions = basket(snap, day)
        return (positions, snap.get("collectedAt")) if positions is not None else None

    raw, count = set(), 0
    for f in funds:
        comp = f.get("comparison") or {}
        if len(days) < 2 or comp.get("to") != end or comp.get("from") != days[-2]:
            continue
        for row in comp["changes"]:
            if row["kind"] in {"entry", "increase", "decrease", "exit"}:
                raw.add((f["ticker"], security_key(row["code"])))
                count += 1
    result = build(funds, days, end, load, raw)
    result["securityAliases"] = aliases
    result["coverage"]["rawChanges"] = count
    return result


if __name__ == "__main__":
    result = collect(ROOT)
    atomic_json(ROOT / "data/etf-intelligence.json", result)
    print("ETF intelligence:", result["asOf"], result["coverage"], "signals", len(result["signals"]))
