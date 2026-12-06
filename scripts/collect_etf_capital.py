"""Collect dated issuer capital disclosures and derive basket-based exposure estimates."""
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from urllib.parse import urljoin, urlsplit, parse_qs

import requests
from bs4 import BeautifulSoup

from collect_etf import ROOT, KST, atomic_write
from build_etf_overlap import security_key


def number(value):
    if value is None or isinstance(value, bool):
        raise ValueError("missing amount")
    n = float(str(value).replace(",", ""))
    if not math.isfinite(n) or n <= 0:
        raise ValueError("invalid amount")
    return n


def whole(value):
    n = number(value)
    if not n.is_integer():
        raise ValueError("expected integer")
    return int(n)


def num_text(text, suffix):
    match = re.fullmatch(r"([\d,]+(?:\.\d+)?)\s*" + suffix, text.strip())
    if not match:
        raise ValueError("issuer unit changed")
    return number(match[1])


def observation(day, aum, step, nav, cu, **extra):
    return {"date": date.fromisoformat(day.replace(".", "-")).isoformat(),
            "aumKrw": whole(aum), "aumPrecisionKrw": step,
            "navKrw": number(nav) if nav is not None else None, "cuSize": whole(cu) if cu is not None else None,
            "listedUnits": None, "impliedUnits": None, "netCreationKrw": None, **extra}


def implied_units(aum, nav):
    # Bound using the precision actually published. Whole-won AUM and six decimal
    # NAV normally identify exactly one possible outstanding unit count for DS.
    value = Decimal(str(nav))
    if value <= 0:
        return None
    precision = Decimal(1).scaleb(value.as_tuple().exponent)
    # Sources can truncate decimals or round them to nearest. Use a full
    # displayed unit on either side for both AUM and NAV. Reject the result
    # whenever that conservative interval allows multiple integer counts.
    total = Decimal(str(aum))
    if value <= precision:
        return None
    lo = ((total - 1) / (value + precision)).to_integral_value(rounding=ROUND_CEILING)
    hi = ((total + 1) / (value - precision)).to_integral_value(rounding=ROUND_FLOOR)
    return int(lo) if lo == hi and lo > 0 else None


def get(session, url, **params):
    response = session.get(url, params=params, timeout=(5, 16))
    response.raise_for_status()
    return response


def html(response):
    return BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")


def field(soup, label):
    node = soup.find(string=lambda text: text and text.strip() == label)
    if not node or not node.parent.find_next_sibling():
        raise ValueError("missing field: " + label)
    return node.parent.find_next_sibling().get_text(" ", strip=True)


def ds_data(fund, session):
    page = html(get(session, fund["sourceUrl"]))
    for script in page.select("script"):
        block = script.string or ""
        if '"navHistory"' not in block.replace('\\"', '"') or not block.startswith("self.__next_f.push("):
            continue
        text = json.loads(block[len("self.__next_f.push("):-1])[1]
        if '"fund":' not in text:
            continue
        product = json.JSONDecoder().raw_decode(text.partition('"fund":')[2])[0]
        if product["ticker"] != fund["ticker"]:
            raise ValueError("DS product mismatch")
        latest = product["latestPrice"]
        points = {}
        levels = {}
        for row in product["navHistory"]:
            if row.get("aum") is None or row.get("nav") is None:
                continue
            obs = observation(row["date"], row["aum"], 1, row["nav"], product["unitSize"],
                              impliedUnits=implied_units(row["aum"], row["nav"]),
                              cuSizeBasis="issuer_product_terms")
            points[obs["date"]] = obs
            if row.get("indexValue") and float(row["indexValue"]) > 0:
                levels[obs["date"]] = (obs["navKrw"], number(row["indexValue"]))
        current = points.get(latest["date"])
        if not current or current["aumKrw"] != whole(latest["aum"]) or abs(current["navKrw"] - number(latest["nav"])) > .01:
            raise ValueError("DS closing history mismatch")
        return points, product["benchmark"], levels
    raise ValueError("DS fund data missing")


def samsung_data(fund, session):
    page = urlsplit(fund["sourceUrl"])
    pid = parse_qs(page.query)["id"][0]
    prefix = "/api/v1/product/etf/" if fund["brand"] == "KoAct" else "/api/v1/kodex/product/"
    data = get(session, f"{page.scheme}://{page.netloc}{prefix}{pid}.do").json()
    p = data["info"]["product"]
    if p["fId"] != pid or p["stkTicker"] != fund["ticker"]:
        raise ValueError("Samsung fund identity mismatch")
    levels = {date.fromisoformat(r["EVAL_D"]).isoformat(): (number(r["F_P"]), number(r["BM_IDX"]))
              for r in data["suik"]["standardList"] if r.get("BM_IDX") and float(r["BM_IDX"]) > 0}
    day = date.fromisoformat(p["gijunYMD"]).isoformat()
    nav = next((r["F_P"] for r in data["suik"]["standardList"] if date.fromisoformat(r["EVAL_D"]).isoformat() == day), None)
    return {day: observation(day, number(p["nav"]) * 100_000_000, 100_000_000, nav, p["qPerCu"])}, p.get("bmIdx"), levels


def time_data(fund, session):
    soup = html(get(session, fund["sourceUrl"]))
    if not soup.title or "(" + fund["ticker"] + ")" not in soup.title.get_text():
        raise ValueError("TIME fund identity mismatch")
    aum = soup.select_one(".amount")
    stamp = aum.parent.select_one(".standard").get_text(" ", strip=True)
    match = re.search(r"(\d{4}\.\d\d\.\d\d)\s*기준", stamp)
    if not match:
        raise ValueError("TIME observation date missing")
    obs = observation(match[1], num_text(field(aum, "순자산총액"), "억원") * 100_000_000,
                      100_000_000, num_text(field(aum, "기준가"), "원"), field(soup, "설정단위(좌)"))
    levels = {}
    name = None
    try:
        node = soup.select_one("#etfInformation").find(string=lambda t: t and t.strip() == "비교지수")
        name = node.parent.find_next_sibling().find(string=True, recursive=False).strip()
        idx = parse_qs(urlsplit(fund["sourceUrl"]).query)["idx"][0]
        data = get(session, urljoin(fund["sourceUrl"], "chart_json.php"), idx=idx, period="1m").json()
        # The issuer's chart expresses cumulative returns in percent from
        # one shared base, not NAV or index levels. Rebase both series.
        if len(data["dates"]) == len(data["navPrices"]) == len(data["bmPrices"]):
            for day, nav_pct, bm_pct in zip(data["dates"], data["navPrices"], data["bmPrices"]):
                if nav_pct not in ("", None) and bm_pct not in ("", None):
                    levels[date.fromisoformat(day).isoformat()] = (number(100 + float(nav_pct)), number(100 + float(bm_pct)))
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        pass
    return {obs["date"]: obs}, name, levels


def sol_data(fund, session):
    from etf_sol import FUNDS
    fid = FUNDS[fund["id"]]
    soup = html(get(session, "https://www.soletf.com/ko/fund/etf/summary/" + fid))
    if not soup.title or "(" + fund["ticker"] + ")" not in soup.title.get_text():
        raise ValueError("SOL summary identity mismatch")
    match = re.search(r"기준일\s+(\d{4})년\s*(\d+)월\s*(\d+)일", soup.get_text(" ", strip=True))
    if not match:
        raise ValueError("SOL summary date missing")
    day = date(*map(int, match.groups())).isoformat()
    navs = get(session, "https://www.soletf.com/api/fund/basePriceList", fund_cd=fid,
               date_from=day.replace("-", ""), date_to=day.replace("-", "")).json()
    nav = next((r["FUND_PRI"] for r in navs if r["ETF_CD6"] == fund["ticker"] and r["FUND_CD"] == fid
                and date.fromisoformat(r["WORK_DT"]).isoformat() == day), None)
    obs = observation(day, num_text(field(soup, "순자산총액"), "억원") * 100_000_000, 100_000_000,
                      nav, num_text(field(soup, "설정단위"), "좌"))
    return {day: obs}, None, {}


def tiger_data(fund, session):
    soup = html(get(session, fund["sourceUrl"]))
    if field(soup, "종목코드(단축코드)") != fund["ticker"]:
        raise ValueError("TIGER identity mismatch")
    main = soup.select_one(".lead-main")
    stamp = main.select_one(".pop-header-info").get_text(" ", strip=True)
    match = re.fullmatch(r"기준일\s+(\d{4}\.\d\d\.\d\d)\s+(\d\d:\d\d):\d\d", stamp)
    if not match or match[2] < "15:30":
        raise ValueError("TIGER closing observation unavailable")
    # The first tile is indicative NAV and may be the last traded price. Do
    # not reuse it as the final per-unit NAV.
    obs = observation(match[1], num_text(field(soup, "순자산총액"), "억원") * 100_000_000, 100_000_000,
                      None, field(soup, "설정단위(1CU)"))
    return {obs["date"]: obs}, None, {}


def hanaro_data(fund, session):
    soup = html(get(session, fund["sourceUrl"]))
    if soup.select_one('input[data-target="uid"]')["value"] != fund["sourceUrl"].rsplit("/", 1)[-1] or fund["ticker"] not in soup.get_text():
        raise ValueError("HANARO identity mismatch")
    node = soup.find(string=lambda x: x and x.strip() == "규모")
    section = node.parent.parent.parent
    text = section.get_text(" ", strip=True)
    stamp = re.search(r"기준일\s*:\s*(\d{4}\.\d\d\.\d\d)", text)
    if not stamp:
        raise ValueError("HANARO date missing")
    obs = observation(stamp[1], num_text(field(section, "규모"), "억") * 100_000_000, 1_000_000,
                      num_text(field(section, "기준가격"), "원"), num_text(field(section, "설정단위"), "좌"))
    return {obs["date"]: obs}, None, {}


def midas_records(doc, text_result, table_result):
    selected = doc.select_one(".basicTab li.on[data-code]")
    if not selected or selected["data-code"] != "54851" or not text_result.get("result") or not table_result.get("success"):
        raise ValueError("MIDAS class or response mismatch")
    day = date.fromisoformat(selected["data-max-date"]).isoformat()
    values = text_result["texts"]
    obs = observation(day, num_text(values["qty"], "억원") * 100_000_000, 1_000_000, values["nav"], None)
    grid = BeautifulSoup(table_result["data"], "html.parser").find("table", summary="수익률 데이터")
    levels = {}
    for row in grid.select("tbody tr"):
        cells = [cell.get_text(strip=True) for cell in row.find_all("td", recursive=False)]
        if len(cells) == 5 and cells[3] not in ("", "-"):
            levels[date.fromisoformat(cells[0]).isoformat()] = (number(cells[1]), number(cells[3]))
    if not levels or max(levels) != day or levels[day][0] != obs["navKrw"]:
        raise ValueError("MIDAS latest class valuation disagrees with dated NAV table")
    return {day: obs}, field(doc.select_one(".fundDetailInfo"), "벤치마크"), levels


def midas_data(fund, session):
    from etf_returns_midas import ENDPOINT, SOURCE
    if fund["sourceUrl"] != SOURCE or fund["ticker"] != "0191B0":
        raise ValueError("MIDAS product mismatch")
    doc = html(get(session, SOURCE))
    script = doc.find("script", string=re.compile(r"var ma_params\s*="))
    params = json.loads(re.search(r"var ma_params\s*=\s*(\{[^;]+\});", script.get_text())[1])
    if params["fund_code"] != "81642" or params["ajaxurl"] != ENDPOINT:
        raise ValueError("MIDAS product parameters changed")
    def query(action):
        response = session.post(ENDPOINT, data={"action": action, "class_code": "54851", "fund_code": "81642",
                                                "period": "", "nonce": params["nonce"]}, timeout=(5, 16))
        response.raise_for_status()
        return json.loads(response.content)
    return midas_records(doc, query("ma_fund_text_fields"), query("ma_fund_yield_table"))


def benchmark(name, levels, as_of, sessions):
    if not name or as_of not in sessions:
        return None
    index = sessions.index(as_of)
    if index < 5:
        return None
    start = sessions[index-5]
    if start not in levels or as_of not in levels:
        return None
    nav0, idx0 = levels[start]
    nav1, idx1 = levels[as_of]
    performance = (nav1/nav0 - 1) * 100
    comparison = (idx1/idx0 - 1) * 100
    return {"name": name, "from": start, "to": as_of, "fundPct": round(performance, 6),
            "benchmarkPct": round(comparison, 6), "excessPct": round(performance - comparison, 6)}


def basket(fund, day):
    def positions(snap):
        result = {}
        for row in snap["holdings"]:
            key = security_key(row["code"]) if row["assetType"] == "security" else None
            if not key:
                continue
            if key in result:
                return None
            result[key] = row
        return result
    for key in ("latest", "previous"):
        snap = fund.get(key)
        if snap and snap["date"] == day and snap["complete"]:
            return positions(snap)
    path = ROOT / "data/etf-history" / fund["ticker"] / day / "latest.json"
    if path.is_file():
        snap = json.loads(path.read_bytes())
        if snap["date"] == day and snap["complete"]:
            return positions(snap)
    return None


def estimates(obs, old, end, start):
    if end is None:
        return {}
    result = {}
    current_units = obs.get("listedUnits") or obs.get("impliedUnits")
    old_units = (old.get("listedUnits") or old.get("impliedUnits")) if old else None
    for code in sorted(set(end) | set(start or {})):
        h = end.get(code)
        q = h.get("quantity") if h else 0
        w = h.get("weightPct") if h else 0
        quantity = q * current_units / obs["cuSize"] if q is not None and current_units and obs.get("cuSize") else None
        delta = allocation = creation = allocation_value = creation_value = None
        if start is not None and comparable(obs, old) and old_units and current_units and q is not None and obs.get("cuSize") and obs["cuSize"] == old.get("cuSize"):
            prev = start[code].get("quantity") if code in start else 0
            if prev is not None:
                prior_cus = old_units / old["cuSize"]
                allocation = (q - prev) * prior_cus
                creation = q * (current_units / obs["cuSize"] - prior_cus)
                delta = allocation + creation
                # Exited stocks lack a current valuation. Keep quantity effect
                # and leave the money effect unavailable.
                value = h.get("marketValue") if h else None
                if q > 0 and value is not None and value > 0:
                    allocation_value = round(allocation * value / q)
                    creation_value = round(creation * value / q)
        result[code] = {"estimatedValueKrw": round(obs["aumKrw"] * w / 100) if w is not None else None,
                        "estimatedQuantity": quantity, "quantityDelta": delta,
                        "allocationQuantityDelta": allocation, "creationQuantityDelta": creation,
                        "allocationValueKrw": allocation_value, "creationValueKrw": creation_value}
    return result


READERS = {"DS": ds_data, "TIME": time_data, "KODEX": samsung_data, "KoAct": samsung_data,
           "SOL": sol_data, "HANARO": hanaro_data, "TIGER": tiger_data, "MIDAS": midas_data}


def comparable(current, previous):
    return bool(previous and current.get("navKrw") and previous.get("navKrw")
                and .6 < current["navKrw"] / previous["navKrw"] < 1.6)


def merge_observation(stored, incoming):
    if not stored:
        return dict(incoming)
    # Keep the best dated AUM precision, including externally confirmed
    # listed units when an issuer temporarily omits them from a response.
    result = dict(stored)
    replace_aum = incoming["aumPrecisionKrw"] <= stored["aumPrecisionKrw"]
    if replace_aum:
        result.update(aumKrw=incoming["aumKrw"], aumPrecisionKrw=incoming["aumPrecisionKrw"])
    for key, value in incoming.items():
        if key not in {"aumKrw", "aumPrecisionKrw", "netCreationKrw", "impliedUnits"} and value is not None:
            result[key] = value
    # An AUM/NAV revision invalidates an older derived unit count.
    if (result["aumKrw"], result.get("navKrw")) != (stored["aumKrw"], stored.get("navKrw")):
        result["impliedUnits"] = None
    if replace_aum and incoming.get("navKrw") is not None and incoming.get("aumPrecisionKrw") == 1:
        result["impliedUnits"] = incoming.get("impliedUnits")
    return result


def collect_fund(fund, prior, sessions, now):
    reader = READERS.get(fund["brand"])
    history = {r["date"]: r for r in prior.get("history", []) if r["date"] in sessions}
    bench = prior.get("benchmark")
    status = "unsupported"
    if reader:
        try:
            with requests.Session() as session:
                updates, name, levels = reader(fund, session)
            updates = {k:v for k,v in updates.items() if k in sessions}
            if not updates:
                raise ValueError("no dated trading-session observation")
            for day, record in updates.items():
                history[day] = merge_observation(history.get(day), record)
            latest = max(history)
            candidate = benchmark(name, levels, latest, sessions)
            if candidate or not bench or bench["to"] != latest:
                bench = candidate
            status = "current" if max(updates) == sessions[-1] else "cached" if max(updates) < latest else "delayed"
        except (OSError, requests.RequestException, ValueError, KeyError, AttributeError, TypeError, IndexError):
            status = "cached" if history else "unavailable"
    last = max(history, default=None)
    for i, day in enumerate(sessions):
        if i == 0 or day not in history:
            continue
        current = history[day]
        prev = history.get(sessions[i-1])
        units = current.get("listedUnits") or current.get("impliedUnits")
        old_units = (prev.get("listedUnits") or prev.get("impliedUnits")) if prev else None
        current["netCreationKrw"] = None
        if units and old_units and comparable(current, prev):
            current["netCreationKrw"] = round((units - old_units) * current["navKrw"])
    positions = {}
    if last:
        idx = sessions.index(last)
        previous = sessions[idx-1] if idx else None
        positions = estimates(history[last], history.get(previous), basket(fund, last), basket(fund, previous) if previous else None)
    return {"sourceUrl": fund["sourceUrl"], "asOf": last, "status": status,
            "lastAttemptAt": now if reader else None, "history": [history[k] for k in sorted(history)],
            "positions": positions, "benchmark": bench}


def main():
    public = ROOT / "data"
    funds = json.loads((public / "etf-changes.json").read_bytes())["etfs"]
    market = json.loads((public / "dashboard.json").read_bytes())["series"]["kospi_ecos"]
    sessions = sorted(p["date"] for p in market["points"])[-125:]
    path = public / "etf-capital.json"
    previous = json.loads(path.read_bytes()).get("funds", {}) if path.exists() else {}
    now = datetime.now(KST).isoformat(timespec="seconds")
    def run(fund):
        return fund["ticker"], collect_fund(fund, previous.get(fund["ticker"], {}), sessions, now)
    with ThreadPoolExecutor(max_workers=3) as pool:
        result = dict(pool.map(run, funds))
    data = {"schemaVersion": 1, "asOf": sessions[-1], "generatedAt": now, "funds": result}
    atomic_write(path, (json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode())
    print(f"ETF capital: {sum(bool(f['asOf']) for f in result.values())}/{len(funds)} dated issuer disclosures.")


if __name__ == "__main__":
    main()
