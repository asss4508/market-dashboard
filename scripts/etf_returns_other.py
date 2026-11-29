"""Read per-unit NAV from the same tables shown on the issuers' product pages."""
from datetime import date
import math
import re

from bs4 import BeautifulSoup

from collect_etf import FUNDS
from etf_sol import FUNDS as SOL_CODES


def page(session, url, **params):
    response = session.get(url, params=params, timeout=(6, 25))
    response.raise_for_status()
    return response.content


def listing_date(soup, label):
    cell = soup.find(string=lambda text: text and text.strip() == label)
    value = cell.parent.find_next_sibling() if cell else None
    if value is None:
        raise ValueError("Missing issuer listing date")
    return date.fromisoformat(value.get_text(strip=True).replace(".", "-"))


def record(prices, day, value, listed, as_of):
    if value in (None, "", "-") or not listed <= day <= as_of:
        return
    price = float(str(value).replace(",", ""))
    if not math.isfinite(price) or price <= 0 or (day.isoformat() in prices and prices[day.isoformat()] != price):
        raise ValueError("Invalid or conflicting per-unit NAV")
    prices[day.isoformat()] = price


def collect_other(fund, as_of, session):
    if fund == "midas":
        from etf_returns_midas import collect_midas
        return collect_midas(session, as_of)
    ticker, brand, _, url = FUNDS[fund]
    html = page(session, url.split("?tabIndex")[0]) if brand == "SOL" else page(session, url)
    soup = BeautifulSoup(html, "html.parser", from_encoding="utf-8")
    prices = {}
    if brand == "SOL":
        listed = listing_date(soup, "상장일")
        response = session.get("https://www.soletf.com/api/fund/basePriceList", params={
            "fund_cd": SOL_CODES[fund], "date_from": listed.strftime("%Y%m%d"), "date_to": as_of.strftime("%Y%m%d"),
        }, timeout=(6, 25))
        response.raise_for_status()
        for row in response.json():
            if row["FUND_CD"] != SOL_CODES[fund] or row["ETF_CD6"] != ticker:
                raise ValueError("SOL NAV product mismatch")
            record(prices, date.fromisoformat(row["WORK_DT"]), row["FUND_PRI"], listed, as_of)
    elif fund == "hanaro":
        listed = listing_date(soup, "최초상장일")
        uid = soup.select_one('input[data-target="uid"]')["value"]
        if uid != url.rsplit("/", 1)[1] or ticker not in soup.get_text():
            raise ValueError("HANARO NAV product mismatch")
        raw = page(session, f"https://www.hanaroetf.com/api/v1/fund/{uid}/get-fund-closing-price",
                   startDate=listed.isoformat(), endDate=as_of.isoformat())
    elif fund == "tiger":
        listed = listing_date(soup, "상장일")
        isin = soup.select_one('input[name="ksdFund"]')["value"]
        if ticker not in isin:
            raise ValueError("TIGER NAV product mismatch")
        raw = page(session, url.split("index.do")[0] + "price/excel.do", ksdFund=isin, jongCode=ticker,
                   startDate=listed.strftime("%Y%m%d"), endDate=as_of.strftime("%Y%m%d"))
    else:
        raise ValueError("Unsupported issuer")
    if brand != "SOL":
        if "기준가격" not in (soup.get_text() if fund == "hanaro" else raw.decode("utf-8")):
            raise ValueError("Missing NAV table")
        table = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
        for row in table.select("tr"):
            cells = [c.get_text(strip=True) for c in row.select("th,td")]
            if cells and re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", cells[0]):
                if len(cells) != (6 if fund == "hanaro" else 8):
                    raise ValueError("Issuer NAV columns changed")
                record(prices, date.fromisoformat(cells[0].replace(".", "-")), cells[3], listed, as_of)
    if not prices:
        raise ValueError("Issuer published no NAV observations")
    return listed.isoformat(), prices
