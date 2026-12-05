"""Cross-check two published after-close investor tables for local use."""

import json
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser


DAUM = "https://finance.daum.net/domestic/investors"
TRADER = "https://trader.ai.kr/market/investor-flow"
MARKETS = ("KOSPI", "KOSDAQ")
FIELDS = (("institution", "inst"), ("individual", "retail"))


class PublishedTables(HTMLParser):
    """Read the page's serialized chart props without executing any JavaScript."""

    def __init__(self):
        super().__init__()
        self.markets = None
        self.script = False

    def handle_starttag(self, tag, attrs):
        self.script = tag == "script"

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = False

    def handle_data(self, text):
        prefix = "self.__next_f.push("
        if not self.script or not text.startswith(prefix):
            return
        frame = json.loads(text[len(prefix):].rstrip(";").removesuffix(")"))
        if frame[0] != 1 or not isinstance(frame[1], str):
            return
        for line in frame[1].splitlines():
            if '"markets":{' not in line:
                continue
            section = json.loads(line.split(":", 1)[1])
            if not isinstance(section, list) or len(section) != 4 or not isinstance(section[3], dict):
                continue
            tables = section[3].get("markets", {})
            if all(isinstance(tables.get(m), list) for m in MARKETS):
                if self.markets is not None:
                    raise ValueError("ambiguous published EOD tables")
                self.markets = tables


def daum_rows(session, market, first, last):
    found = {}
    previous = None
    for page in range(1, 201):
        resp = session.get(f"https://finance.daum.net/api/investor/{market}/days",
                           params={"page": page, "perPage": 50, "details": "true"},
                           headers={"Referer": f"{DAUM}/{market}"}, timeout=(6, 18))
        resp.raise_for_status()
        data = resp.json(parse_float=Decimal)
        if data["code"] != 200 or data["currentPage"] != page or not data["data"]:
            raise ValueError("incomplete Daum page")
        for row in data["data"]:
            day = datetime.strptime(row["date"], "%Y-%m-%d 00:00:00").date()
            if previous is not None and day >= previous:
                raise ValueError("unordered Daum dates")
            previous = day
            if day < first:
                return found
            if day <= last:
                values = {}
                for kind, _ in FIELDS:
                    raw = row[kind + "StraightPurchasePrice"]
                    if type(raw) not in (int, Decimal) or abs(raw) >= 2**53 or raw != int(raw):
                        raise ValueError("invalid won amount")
                    values[kind] = int(raw)
                found[day.isoformat()] = values
        if page == data["totalPages"]:
            return found
    raise ValueError("Daum history too long")


def collect_eod(session, first, last):
    resp = session.get(TRADER, timeout=(6, 18))
    resp.raise_for_status()
    published = PublishedTables()
    published.feed(resp.content.decode("utf-8"))
    if not published.markets:
        raise ValueError("missing KRX EOD tables")
    result = {}
    for market in MARKETS:
        daum = daum_rows(session, market, first, last)
        checked = {}
        for row in published.markets[market]:
            day = row["date"]
            if not first <= date.fromisoformat(day) <= last or day not in daum:
                continue
            if day in checked:
                raise ValueError("duplicate published EOD date")
            for kind, field in FIELDS:
                millions = row[field]
                if type(millions) != int or abs(millions * 1_000_000 - daum[day][kind]) > 500_000:
                    raise ValueError("EOD providers disagree")
            checked[day] = daum[day]
        result[market] = checked
    return result
