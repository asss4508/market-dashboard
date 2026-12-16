"""Reconstruct daily market breadth since 2020 from per-stock closing histories.

The published daily aggregates (scripts/breadth.py) reach back only as far as
the source's 30-session archive. This rebuilds the same measures from each
stock's closing-price history so the breadth menu can show several years.

Only stocks that are listed today (plus a few recent delistings) have
histories, so earlier years miss stocks that were delisted or merged since
(survivorship). The output is labelled as a reconstruction, is display-only and
never feeds the scores or backtests.

Usage: python scripts/breadth_history.py [--refresh] [--download-only]
"""
import argparse
import json
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://aikstockdata.com/data/public/"
CACHE = ROOT / "outputs" / "breadth-history"
OUTPUT = ROOT / "data" / "breadth-history.json"
LICENSE = "aiksd-public-1.1"
KST = timezone(timedelta(hours=9))
CODE_CHARS = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")

session = requests.Session()
session.headers.update({"User-Agent": "market-dashboard-breadth-backfill/1.0"})


def get_json(url):
    for attempt in range(4):
        try:
            response = session.get(url, timeout=30)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    return None


def valid_code(code):
    return isinstance(code, str) and len(code) == 6 and set(code) <= CODE_CHARS


def universe():
    """Market and name of every stock the source lists today, by code."""
    index = get_json(BASE + "search_index_rows.json")
    if not index or index.get("license", {}).get("id") != LICENSE:
        raise RuntimeError("stock list or its license could not be verified")
    columns = index["columns"]
    code_at, name_at, market_at = columns.index("c"), columns.index("n"), columns.index("m")
    stocks = {row[code_at]: (row[market_at], row[name_at]) for row in index["rows"] if valid_code(row[code_at])}
    if len(stocks) < 2000:
        raise RuntimeError("stock list is unexpectedly short")
    return stocks


def domestic_common(code, market, name):
    """KOSPI and KOSDAQ common shares of domestic issuers: the population of the published 52-week records.

    Excluding preferred shares (codes not ending in 0), SPACs, REITs, KONEX and foreign issuers
    (codes starting with 9) leaves exactly the 2,512 stocks the source reports as common shares.
    """
    return (market in MA_MARKETS and code.endswith("0") and not code.startswith("9")
            and "스팩" not in name and "리츠" not in name)


def sessions():
    """Trading days from the source's KOSPI close history (2020-01-02 onward)."""
    history = get_json(BASE + "market_index_history.json")
    if not history or history.get("license", {}).get("id") != LICENSE:
        raise RuntimeError("index history or its license could not be verified")
    rows = history["series"]["코스피"]["rows"]
    days = sorted({row[0] for row in rows})
    if len(days) < 1000 or any(len(day) != 8 or not day.isdigit() for day in days):
        raise RuntimeError("index trading days could not be verified")
    return days


def download(code, refresh=False):
    path = CACHE / f"{code}.json"
    if path.exists() and not refresh:
        return path
    data = get_json(BASE + f"s/{code}_history.json")
    if data is None:
        return None
    if data.get("code") != code or data.get("license", {}).get("id") != LICENSE or not isinstance(data.get("rows"), list):
        raise RuntimeError(f"{code}: history file failed validation")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
    return path


def download_all(codes, refresh=False, workers=4):
    CACHE.mkdir(parents=True, exist_ok=True)
    found, missing = {}, []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(download, code, refresh): code for code in sorted(codes)}
        for done, job in enumerate(as_completed(jobs), 1):
            code = jobs[job]
            path = job.result()
            if path is None:
                missing.append(code)
            else:
                found[code] = path
            if done % 250 == 0 or done == len(jobs):
                print(f"histories {done}/{len(jobs)} (missing {len(missing)})", flush=True)
    return found, missing


MA_WINDOWS = (20, 60, 120, 200)
MA_MARKETS = {"KOSPI", "KOSDAQ"}
# 52-week records: a close beyond every close of the previous 365 days, counted only for stocks that
# traded that day and have at least 200 sessions since the last price break (the source's published rule).
RECORD_DAYS = 365
RECORD_HISTORY = 200


def read_history(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    columns = data.get("columns") or ["date", "close", "volume", "open", "high", "low"]
    at = {name: columns.index(name) for name in ("date", "close", "volume")}
    rows = []
    for row in data["rows"]:
        day, close, volume = row[at["date"]], row[at["close"]], row[at["volume"]]
        if isinstance(day, str) and len(day) == 8 and day.isdigit() and isinstance(close, (int, float)) and close > 0:
            rows.append((day, close, volume if isinstance(volume, (int, float)) else None))
    rows.sort()
    breaks = {item["date"] for item in data.get("breaks") or [] if isinstance(item, dict) and isinstance(item.get("date"), str)}
    return rows, breaks


def ordinal(day):
    return datetime.strptime(day, "%Y%m%d").toordinal()


def aggregate(histories, markets, days, record_days=RECORD_DAYS, record_history=RECORD_HISTORY, record_codes=None):
    """Daily counts from {code: (rows, breaks)}. rows are (YYYYMMDD, close, volume) in date order.

    Advances and declines cover every stock; 52-week records only record_codes (all when None);
    moving-average shares only KOSPI and KOSDAQ stocks in markets.
    """
    position = {day: i for i, day in enumerate(days)}
    ordinals = {day: ordinal(day) for day in days}
    n = len(days)
    up, down, flat = [0] * n, [0] * n, [0] * n
    highs, lows = [0] * n, [0] * n
    above = {w: [0] * n for w in MA_WINDOWS}
    eligible = {w: [0] * n for w in MA_WINDOWS}
    for code, (rows, breaks) in histories.items():
        averaged = markets.get(code) in MA_MARKETS
        recorded = record_codes is None or code in record_codes
        previous_close = None
        hi, lo, since_break = [], [], 0          # monotonic stacks as lists of (ordinal, close)
        hi_start = lo_start = 0
        segment, totals, last_index = deque(), dict.fromkeys(MA_WINDOWS, 0), None
        for day, close, volume in rows:
            i = position.get(day)
            if i is None:
                continue
            cut = day in breaks
            # Advance, decline or unchanged against the previous close; a price break is not comparable.
            if previous_close is not None and not cut:
                if close > previous_close:
                    up[i] += 1
                elif close < previous_close:
                    down[i] += 1
                else:
                    flat[i] += 1
            previous_close = close
            # 52-week closing records since the last price break.
            today = ordinals[day]
            if cut:
                hi, lo, hi_start, lo_start, since_break = [], [], 0, 0, 0
            while hi_start < len(hi) and hi[hi_start][0] <= today - record_days:
                hi_start += 1
            while lo_start < len(lo) and lo[lo_start][0] <= today - record_days:
                lo_start += 1
            if recorded and volume and volume > 0 and since_break + 1 >= record_history and hi_start < len(hi):
                if close > hi[hi_start][1]:
                    highs[i] += 1
                if close < lo[lo_start][1]:
                    lows[i] += 1
            while len(hi) > hi_start and hi[-1][1] <= close:
                hi.pop()
            hi.append((today, close))
            while len(lo) > lo_start and lo[-1][1] >= close:
                lo.pop()
            lo.append((today, close))
            since_break += 1
            # Share of stocks above their moving averages: a gap, untraded day or price break restarts the window.
            if not averaged:
                continue
            if not volume or volume <= 0:
                segment, totals, last_index = deque(), dict.fromkeys(MA_WINDOWS, 0), None
                continue
            if cut or last_index != i - 1:
                segment, totals = deque(), dict.fromkeys(MA_WINDOWS, 0)
            segment.append(close)
            for w in MA_WINDOWS:
                totals[w] += close
                if len(segment) > w:
                    totals[w] -= segment[-w - 1]
            if len(segment) > MA_WINDOWS[-1]:
                segment.popleft()
            for w in MA_WINDOWS:
                if len(segment) >= w:
                    eligible[w][i] += 1
                    if close * w > totals[w]:
                        above[w][i] += 1
            last_index = i
    result = []
    for i, day in enumerate(days):
        total = up[i] + down[i] + flat[i]
        if not total:
            continue
        iso = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        complete_year = ordinals[day] - ordinals[days[0]] >= record_days
        row = {"date": iso, "total": total, "up": up[i], "down": down[i], "flat": flat[i],
               "upPct": round(100 * up[i] / total, 2),
               "high52": highs[i] if complete_year else None, "low52": lows[i] if complete_year else None}
        for w in MA_WINDOWS:
            ready = i + 1 >= w and eligible[w][i]
            row[f"ma{w}"] = round(100 * above[w][i] / eligible[w][i], 2) if ready else None
        result.append(row)
    return result


def load_histories(found):
    histories = {}
    for code, path in found.items():
        rows, breaks = read_history(path)
        if rows:
            histories[code] = (rows, breaks)
    return histories


PUBLISHED = {"up": "breadth_up", "down": "breadth_down", "flat": "breadth_flat", "total": "breadth_total",
             "upPct": "breadth_up_pct", "high52": "breadth_high52", "low52": "breadth_low52"}
COLUMNS = ["date", "total", "up", "down", "flat", "upPct", "high52", "low52", *(f"ma{w}" for w in MA_WINDOWS)]


def published_values(dashboard, averages):
    """Published daily aggregates by date, for comparing the reconstruction on overlapping sessions."""
    values = {}
    for field, series in PUBLISHED.items():
        for point in dashboard.get("series", {}).get(series, {}).get("points", []):
            values.setdefault(point["date"], {})[field] = point["value"]
    for row in (averages or {}).get("rows", []):
        for window in row["windows"]:
            if window.get("ready") and window.get("pct") is not None:
                values.setdefault(row["day"], {})[f"ma{window['window']}"] = window["pct"]
    return values


def compare(rows, published):
    """Mean and largest absolute gap against published values on the sessions both cover."""
    by_date = {row["date"]: row for row in rows}
    summary = {}
    for field in COLUMNS[1:]:
        gaps = [by_date[day][field] - values[field] for day, values in published.items()
                if field in values and day in by_date and by_date[day][field] is not None]
        if gaps:
            summary[field] = {"sessions": len(gaps), "meanAbsGap": round(sum(abs(g) for g in gaps) / len(gaps), 2),
                              "maxAbsGap": round(max(abs(g) for g in gaps), 2), "exact": sum(1 for g in gaps if g == 0)}
    return summary


def build(rows, validation, stocks, missing):
    return {
        "schemaVersion": 1,
        "generatedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "method": "reconstruction",
        "source": {"name": "한국주식데이터 종목별 일별 종가 · 원천 금융위원회 공공데이터포털",
                   "url": BASE + "s/{code6}_history.json", "license": LICENSE,
                   "licenseUrl": "https://aikstockdata.com/licenses/aiksd-public-1.1.txt"},
        "coverage": {"from": rows[0]["date"], "to": rows[-1]["date"], "stocks": stocks, "missingHistories": missing},
        "definitions": {
            "counts": "직전 거래일 종가와 비교한 상승·하락·보합 종목 수. 무거래 종목은 보합, 가격 단절(분할·병합)일은 제외",
            "records": f"코스피·코스닥 국내 보통주(우선주·스팩·리츠·외국기업 제외) 중 당일 체결되고 단절 이후 {RECORD_HISTORY}거래일 이상 이력이 있으며 직전 {RECORD_DAYS}일 종가의 최고·최저를 넘어선 종목 수",
            "averages": "코스피·코스닥 종목 중 당일 종가가 20·60·120·200거래일 이동평균보다 높은 비율. 결측·무거래·단절일에 다시 셈",
        },
        "limitations": [
            "현재 상장 종목과 최근 상장폐지 일부의 이력만 있어, 과거로 갈수록 상장폐지·합병된 종목이 빠집니다(생존 편향).",
            "그래서 과거의 하락 종목 수와 52주 신저가 수는 실제보다 적게, 상승 비율은 높게 잡힐 수 있습니다.",
            "전일 대비 기준가 조정(권리락 등)을 반영하지 않은 종가 비교라 공표 집계와 일부 종목이 다를 수 있습니다.",
            "화면 표시용이며 시장 점수와 백테스트에는 쓰지 않습니다.",
        ],
        "validation": validation,
        "columns": COLUMNS,
        "rows": [[row[column] for column in COLUMNS] for row in rows],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refresh", action="store_true", help="download every history again")
    parser.add_argument("--download-only", action="store_true", help="fill the cache and stop")
    args = parser.parse_args(argv)
    stocks = universe()
    days = sessions()
    print(f"stocks {len(stocks)}, sessions {days[0]}~{days[-1]} ({len(days)})", flush=True)
    found, missing = download_all(stocks, refresh=args.refresh)
    if args.download_only:
        return 0
    histories = load_histories(found)
    markets = {code: market for code, (market, _name) in stocks.items()}
    common = {code for code, (market, name) in stocks.items() if domestic_common(code, market, name)}
    rows = aggregate(histories, markets, days, record_codes=common)
    if len(rows) < 1000:
        raise SystemExit("reconstruction is unexpectedly short")
    dashboard = json.loads((ROOT / "data" / "dashboard.json").read_text(encoding="utf-8"))
    averages_path = ROOT / "data" / "breadth-averages.json"
    averages = json.loads(averages_path.read_text(encoding="utf-8")) if averages_path.exists() else None
    validation = compare(rows, published_values(dashboard, averages))
    result = build(rows, validation, len(histories), len(missing))
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(OUTPUT)
    print(f"wrote {OUTPUT.name}: {rows[0]['date']}~{rows[-1]['date']} ({len(rows)} sessions, {len(histories)} stocks)")
    for field, stats in validation.items():
        print(f"  {field}: {stats}")
    return 0


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
