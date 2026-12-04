"""MIDAS KOSDAQ Active per-share NAV, by issuer valuation date (운용일)."""
import json
import re
from datetime import date

from bs4 import BeautifulSoup


SOURCE = "https://midasasset.com/fund/마이다스midas코스닥액티브etf/"
ENDPOINT = "https://midasasset.com/wp-admin/admin-ajax.php"
# New listing base-price notice, effective on 2026-05-19; setup was May 18.
LISTING_SOURCE = "https://etp.nhqv.com/publicannounce/202658448"
LISTING = date(2026, 5, 19)


def parse_nav_table(html, as_of):
    soup = BeautifulSoup(html, "html.parser")
    grid = soup.find("table", summary="수익률 데이터")
    if not grid:
        raise ValueError("MIDAS NAV table missing")
    heads = [[c.get_text(strip=True) for c in row.select("th")] for row in grid.select("thead tr")]
    if len(heads) != 2 or heads[0][:2] != ["일자", "펀드(원)"] or heads[1][:2] != ["기준가격", "전일대비"]:
        raise ValueError("MIDAS fund NAV columns changed")
    observations = {}
    seen = set()
    for row in grid.select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 5:
            raise ValueError("MIDAS NAV row layout changed")
        day = date.fromisoformat(cells[0].get_text(strip=True))
        value = cells[1].get_text(strip=True)
        if day in seen or not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
            raise ValueError("Unexpected MIDAS NAV date or price")
        seen.add(day)
        nav = float(value.replace(",", ""))
        if not 0 < nav < float("inf"):
            raise ValueError("Invalid MIDAS per-share NAV")
        if LISTING <= day <= as_of:
            observations[day.isoformat()] = nav
    if not observations:
        raise ValueError("MIDAS has no published observations in range")
    return observations


def collect_midas(session, as_of):
    target = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    page = session.get(SOURCE, timeout=(6, 16))
    page.raise_for_status()
    doc = BeautifulSoup(page.content, "html.parser")
    script = doc.find("script", string=re.compile(r"\bvar ma_params\s*="))
    args = re.search(r"var ma_params\s*=\s*(\{[^;]+\});", script.get_text()) if script else None
    selected = doc.select_one(".basicTab li.on[data-code]")
    if not args or not selected:
        raise ValueError("MIDAS issuer fund parameters missing")
    params = json.loads(args[1])
    if params.get("fund_code") != "81642" or selected["data-code"] != "54851" or params.get("ajaxurl") != ENDPOINT:
        raise ValueError("MIDAS issuer fund identity mismatch")
    payload = {"action": "ma_fund_yield_table", "class_code": selected["data-code"],
               "fund_code": params["fund_code"], "period": "", "nonce": params["nonce"]}
    response = session.post(ENDPOINT, data=payload, timeout=(6, 20))
    response.raise_for_status()
    # The issuer serves UTF-8 JSON with an optional byte order mark.
    data = json.loads(response.content)
    if data.get("success") is not True or not isinstance(data.get("data"), str):
        raise ValueError("MIDAS NAV request failed")
    return LISTING.isoformat(), parse_nav_table(data["data"], target)
