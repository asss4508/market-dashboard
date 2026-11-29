"""Refresh a private, offline KRX-market flow report. No credentials or public uploads."""

import html
import json
import os
import re
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter, Retry


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "personal-flows"
KST = timezone(timedelta(hours=9))
START = date(2026, 10, 15)
SOURCE = "https://stock.naver.com/market/stock/kr/trend/trader"
DAILY = "https://stock.naver.com/api/domestic/market/trend/daily"
INSTITUTIONS = ("1000", "2000", "3000", "3100", "4000", "5000", "6000")
MARKETS = ("KOSPI", "KOSDAQ")


def amounts(row):
    records = row["netAmounts"]
    by_code = {v["investorGubun"]: v for v in records}
    if len(records) != len(by_code) or set(by_code) != set(INSTITUTIONS + ("7000", "7100", "8000", "9000", "9001")):
        raise ValueError("unexpected investor classification")
    def net(code):
        item = by_code[code]
        values = [str(item[k]) for k in ("buyPrice", "sellPrice", "diffValue")]
        if not all(re.fullmatch(r"-?\d+", value) for value in values):
            raise ValueError("invalid amount")
        buy, sell, diff = map(int, values)
        if min(buy, sell) < 0 or buy - sell != diff:
            raise ValueError("net purchase mismatch")
        return diff
    return {"institution": sum(net(code) for code in INSTITUTIONS), "individual": net("8000")}


def collect(session, market, first, last):
    result = {}
    previous = None
    for page in range(200):
        response = session.get(DAILY, params={"tradeType": "KRX", "marketType": market,
            "bizdate": last.strftime("%Y%m%d"), "startIdx": page, "pageSize": 30},
            timeout=(6, 18))
        response.raise_for_status()
        data = response.json()
        rows = data["content"]
        if not rows or int(data["number"]) != page or int(data["numberOfElements"]) != len(rows):
            raise ValueError("missing page")
        for row in rows:
            day = datetime.strptime(row["bizdate"], "%Y%m%d").date()
            if previous is not None and day >= previous:
                raise ValueError("invalid date order")
            previous = day
            if day < first:
                return result
            if day <= last and not row["time"]:
                result[day.isoformat()] = amounts(row)
        if str(data["last"]).lower() == "true":
            return result
    raise ValueError("history too long")


def write(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as stream:
        stream.write(text)
    try:
        os.replace(stream.name, path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def report(rows, attempted, error):
    body = []
    def td(won):
        return f'<td class="{"up" if won > 0 else "down" if won < 0 else ""}">{won / 100_000_000:+,.2f}</td>'
    for day, pair in sorted(rows.items(), reverse=True):
        columns = []
        for kind in ("institution", "individual"):
            values = [pair[m][kind] for m in MARKETS]
            columns.extend(td(v) for v in [sum(values), *values])
        body.append("<tr><th>" + html.escape(day) + "</th>" + "".join(columns) + "</tr>")
    recent = max(rows, default="없음")
    summary = f"마지막 관측일 {recent} · {len(rows)}거래일 · 수집 시각 {attempted}"
    if error:
        summary += " · 이번 조회 실패. 직전 검증 자료를 표시합니다."
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>기관·개인 일별 순매수</title><style>
body{{font:16px/1.6 system-ui,sans-serif;margin:3vh auto;padding:0 16px;max-width:1000px;color:#182c40;background:#f7f9fc}}
h1{{font-size:clamp(24px,4vw,34px)}} .scroll{{overflow:auto;max-height:70vh;background:white}}table{{border-collapse:separate;border-spacing:0;width:100%;font-variant-numeric:tabular-nums}}
th,td{{white-space:nowrap;padding:7px 12px;border-bottom:1px solid #dbe2ed;text-align:right}}thead{{position:sticky;top:0;background:#193850;color:white}}thead th{{text-align:center}}.up{{color:#aa2731}}.down{{color:#17559a}}a{{color:#155b89}}small{{color:#47586e}}
</style><main><h1>기관·개인 일별 순매수</h1><p>{html.escape(summary)}</p>
<p>단위는 억원입니다. 양수는 순매수, 음수는 순매도입니다. 합계는 같은 거래일의 코스피와 코스닥을 더한 값입니다.</p>
<div class="scroll"><table><thead><tr><th rowspan="2">거래일</th><th colspan="3">기관 순매수</th><th colspan="3">개인 순매수</th></tr>
<tr><th>합계</th><th>코스피</th><th>코스닥</th><th>합계</th><th>코스피</th><th>코스닥</th></tr></thead><tbody>{''.join(body)}</tbody></table></div>
<p><small>개인용 · KRX 거래 기준. 기관은 금융투자·보험·투신·사모·은행·기타금융·연기금 등의 합계입니다.</small><br>
<a href="{SOURCE}">Npay 증권 원문</a> · <a href="https://asss4508.github.io/market-dashboard/#flows">공개 시장 대시보드</a></p></main></html>"""


def run():
    now = datetime.now(KST)
    last = now.date() if now.time() >= time(18, 30) else now.date() - timedelta(days=1)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    store = OUTPUT / "daily.json"
    rows = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    first = max(START, date.fromisoformat(max(rows)) - timedelta(days=45)) if rows else START
    error = None
    try:
        with requests.Session() as session:
            session.mount("https://", HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1,
                          status_forcelist=(502, 503, 504), respect_retry_after_header=False)))
            markets = {m: collect(session, m, first, last) for m in MARKETS}
        dates = set(markets["KOSPI"])
        if not dates or dates != set(markets["KOSDAQ"]):
            raise ValueError("market dates incomplete")
        expected = {d for d in rows if first.isoformat() <= d <= last.isoformat()}
        public = json.loads((ROOT / "data/dashboard.json").read_bytes())
        expected.update(p["date"] for p in public["series"]["kospi_ecos"]["points"]
                        if first.isoformat() <= p["date"] <= last.isoformat())
        if not expected.issubset(dates):
            raise ValueError("missing known sessions")
        rows.update({d: {m: markets[m][d] for m in MARKETS} for d in dates})
        write(store, json.dumps(rows, sort_keys=True))
    except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
        error = type(exc).__name__
    attempted = now.isoformat(timespec="seconds")
    write(OUTPUT / "index.html", report(rows, attempted, error))
    print(json.dumps({"attempt": attempted, "error": error, "days": len(rows), "latest": max(rows, default=None)}))
    return int(bool(error))


if __name__ == "__main__":
    raise SystemExit(run())
