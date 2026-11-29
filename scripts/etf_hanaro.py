"""HANARO's date search rolls a non-publication day back to the last basket."""

from datetime import date, timedelta

from bs4 import BeautifulSoup


UID = "544AEDC931094846"
BASE = "https://www.hanaroetf.com"


def read_table(block, count, holding):
    rows = []
    for tr in block.select("tr"):
        cells = [c.get_text(strip=True) for c in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) != 6 or cells[0] != str(len(rows) + 1):
            raise ValueError("invalid HANARO row")
        rows.append(holding(*cells[1:]))
    if count != len(rows) or not rows:
        raise ValueError("incomplete HANARO holdings")
    return rows


def collect(reader, day, at, holding, snapshot):
    page = BeautifulSoup(reader.get("hanaro", day, BASE + "/fund/" + UID), "html.parser", from_encoding="utf-8")
    latest = date.fromisoformat(page.select_one("#pdfDate")["value"].replace(".", "-"))
    if day > latest:
        return None
    def dated_rows(target):
        response = reader.get("hanaro", target, BASE + "/api/v1/fund/" + UID + "/get-fund-holdings-list",
                              {"baseDate": target.strftime("%Y.%m.%d")})
        fragment = BeautifulSoup(response, "html.parser", from_encoding="utf-8")
        count = int(fragment.select_one('input[name="totalFundHoldingsListSize"]')["value"])
        if count == 0 and not fragment.select("tr"):
            return []
        return read_table(fragment, count, holding)

    rows = dated_rows(day)
    if not rows:
        return None
    if day == latest:
        official = page.select_one("#etfPDF")
        displayed = official.select_one('tbody[data-target="fundHoldingsListTableBody"]')
        total = int(official.select_one('[data-target="pdfTotalCount"]').get_text(strip=True))
        if read_table(displayed, total, holding) != rows:
            raise ValueError("HANARO product page and dated holdings differ")
    elif rows == dated_rows(day - timedelta(days=1)):
        # The response itself has no date. Identical historical rows cannot
        # distinguish a fresh publication from a rolled-back holiday response.
        return None
    return snapshot(day, rows, len(rows), at)
