"""Measure add/drop events using dated Korean closing prices and issuer publication timestamps."""
import csv
import io
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from statistics import mean, median

import requests
from data_pipeline import ROOT, KST, atomic_json

BASE = "https://aikstockdata.com/data/public/"
SOURCE = "https://aikstockdata.com/downloads/history"
CACHE = ROOT / "outputs/etf-study-quotes"


def read_quotes(day, content):
    rows = {}
    for item in csv.DictReader(io.StringIO(content.decode("utf-8-sig"))):
        if item["basDt"] != day:
            raise ValueError("quote date mismatch")
        code = item["종목코드"]
        if item["mrktCtg"] not in ("KOSPI", "KOSDAQ"):
            continue
        if code in rows:
            raise ValueError("duplicate quote")
        close, volume, turnover, shares = (int(item[k]) for k in ("clpr", "trqu", "trPrc", "lstgStCnt"))
        if min(close, volume, turnover, shares) < 0:
            raise ValueError("invalid stock quote")
        if close and shares:
            rows[code] = (close, volume, turnover, item["mrktCtg"], shares)
    if not rows:
        raise ValueError("empty price session")
    return rows


def price_history(days, codes):
    CACHE.mkdir(parents=True, exist_ok=True)
    r = requests.get(BASE + "index.json", timeout=(5, 25))
    r.raise_for_status()
    index = r.json()
    if index["license"]["id"] != "aiksd-public-1.1":
        raise ValueError("unexpected price source license")
    remote = set(index["daily_archive"]["quotes_available_dates"])
    def load(day):
        stamp = day.replace("-", "")
        path = CACHE / (stamp + ".json")
        if path.exists():
            quotes = json.loads(path.read_bytes())
        elif stamp in remote:
            response = requests.get(BASE + "daily/quotes_" + stamp + ".csv", timeout=(6, 30))
            response.raise_for_status()
            quotes = read_quotes(stamp, response.content)
            atomic_json(path, quotes)
        else:
            quotes = {}
        return day, {code: quote for code, quote in quotes.items() if code in codes}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(load, days))


def study(data, prices, funds, benchmarks):
    days = data["sessions"]
    active = {f["ticker"] for f in funds if f["strategy"] == "액티브"}
    cohorts = defaultdict(set)
    excluded = Counter()
    for code, stock in data["stocks"].items():
        for e in stock["events"]:
            if e["ticker"] not in active or e["kind"] not in ("entry", "exit"):
                continue
            if not re.fullmatch(r"[0-9]{5}[0-9A-Z]", code):
                excluded["foreignOrUnmatchedEvents"] += 1
                continue
            at = e.get("availableAt")
            if not at or datetime.fromisoformat(at).astimezone(KST).date().isoformat() != e["date"]:
                excluded["lateOrUnknownEvents"] += 1
                continue
            cohorts[e["date"], code].add(e["kind"])
    indices = {day: i for i, day in enumerate(days)}
    outcomes = defaultdict(list)
    last_exit = {}
    for (day, code), kinds in sorted(cohorts.items()):
        if len(kinds) != 1:
            excluded["mixedStockDays"] += 1
            continue
        kind = next(iter(kinds))
        entry = indices[day] + 1
        for h in (1, 5, 20):
            exit_at = entry + h
            if exit_at >= len(days):
                excluded["immatureWindows"] += 1
                continue
            if entry < last_exit.get((code, h), -1):
                excluded["overlappingWindows"] += 1
                continue
            window = days[entry:exit_at + 1]
            quotes = [prices.get(d, {}).get(code) for d in window]
            if any(q is None or q[1] <= 0 for q in quotes):
                excluded["missingOrSuspendedWindows"] += 1
                continue
            if (len({q[3] for q in quotes}) != 1 or len({q[4] for q in quotes}) != 1
                    or any(abs(b[0] / a[0] - 1) > 0.301 for a, b in zip(quotes, quotes[1:]))):
                excluded["capitalChangeWindows"] += 1
                continue
            first, last = quotes[0], quotes[-1]
            ret = 100 * (last[0] / first[0] - 1)
            index = benchmarks[first[3]]
            a, b = index.get(window[0]), index.get(window[-1])
            excess = ret - 100 * (b / a - 1) if a and b else None
            last_exit[code, h] = exit_at
            outcomes[kind, h].append((day, ret, excess))
    rows = []
    for kind in ("entry", "exit"):
        for h in (1, 5, 20):
            samples = outcomes[kind, h]
            returns = [r for _, r, _ in samples]
            excess = [e for _, _, e in samples if e is not None]
            rows.append({"kind": "new" if kind == "entry" else "exit", "horizon": h, "n": len(returns),
                         "dates": len({d for d, _, _ in samples}), "meanPct": mean(returns) if returns else None,
                         "medianPct": median(returns) if returns else None,
                         "upPct": 100 * sum(r > 0 for r in returns) / len(returns) if returns else None,
                         "excessPct": mean(excess) if excess else None, "benchmarkN": len(excess)})
    stocks = {}
    for code in data["stocks"]:
        observed = [(d, prices[d][code]) for d in days if code in prices.get(d, {})]
        if not observed:
            continue
        first = observed[0][1][0]
        day = observed[-1][0]
        end = indices[day] + 1
        recent = [prices.get(d, {}).get(code) for d in days[max(0, end-20):end]]
        turnover = mean(q[2] for q in recent) if len(recent) == 20 and all(recent) else None
        stocks[code] = {"priceIndex": [{"date": d, "value": round(100*q[0]/first, 3)} for d, q in observed],
                        "averageTurnoverKrw": turnover, "turnoverAsOf": day, "sourceUrl": SOURCE}
    return {"schemaVersion": 1, "asOf": data["asOf"], "priceAsOf": max((d for d in days if prices.get(d)), default=None),
            "rows": rows, "excluded": dict(excluded), "stocks": stocks, "sourceUrl": SOURCE,
            "method": "국내 종목의 액티브 ETF 신규 편입·편출 중 당일 확보한 공시를 사용합니다. 같은 종목·날짜는 한 번 세고 엇갈린 방향은 제외합니다. 다음 거래일 종가부터 1·5·20거래일 뒤 종가까지 측정합니다. 같은 종목의 구간이 겹치면 먼저 관측한 사례만 사용합니다. 초과수익은 같은 시장의 코스피·코스닥 가격지수 대비입니다. 거래정지·상장주식수 변경 구간은 제외합니다. 배당·비용 미반영. 표본이 짧으며 일별 우선순위 자체의 미래 적중률은 검증되지 않았습니다."}


def main():
    base = ROOT / "data"
    data = json.loads((base / "etf-intelligence.json").read_bytes())
    funds = json.loads((base / "etf-changes.json").read_bytes())["etfs"]
    series = json.loads((base / "dashboard.json").read_bytes())["series"]
    benchmarks = {m: {p["date"]: p["value"] for p in series[k]["points"]}
                  for m, k in (("KOSPI", "kospi_ecos"), ("KOSDAQ", "kosdaq_ecos"))}
    prices = price_history(data["sessions"], set(data["stocks"]))
    result = study(data, prices, funds, benchmarks)
    path = base / "etf-signal-study.json"
    if not result["priceAsOf"] or (path.exists() and result["priceAsOf"] < json.loads(path.read_bytes())["priceAsOf"]):
        raise ValueError("no current usable stock closes")
    atomic_json(path, result)
    print(f"ETF study {result['asOf']} with {len(result['stocks'])} stocks")


if __name__ == "__main__":
    main()
