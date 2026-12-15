"""Exercise the deployed ETF tab layout against the site's actual public JSON."""
import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def open_view(page, label):
    """The ETF tab opens on the daily signal view; rankings and overlap live in its sub-views."""
    page.locator(".ei-nav button", has_text=label).click()


def check(page, url, root):
    funds = json.loads((root / "data/etf-changes.json").read_bytes())["etfs"]
    returns = json.loads((root / "data/etf-returns.json").read_bytes())
    page.goto(url + "/#etf", wait_until="networkidle")
    open_view(page, "ETF 성과")
    grid = page.locator(".ep-table")
    rows = grid.locator(":scope > tbody > tr")
    expect(rows).to_have_count(len(funds))
    picker = page.get_by_role("combobox", name="수익률 비교일")
    snapshots = [returns, *returns["alternateDates"].values()]
    ranked_dates = [s["asOf"] for s in snapshots if any(
        f.get("status") in ("current", "cached") and f.get("asOf") == s["asOf"] and
        f["periods"]["week"]["end"] == s["asOf"] and f["periods"]["week"]["value"] is not None
        for f in s["funds"].values())]
    expect(picker).to_have_value(max(ranked_dates))
    picker.select_option(returns["asOf"])
    for label, key in [("1개월", "month"), ("1년", "year"), ("2026년", "year2026"), ("상장 이후", "inception"), ("1주", "week")]:
        w = returns["windows"][key]
        expected = {}
        for f in funds:
            p = returns["funds"][f["ticker"]]["periods"][key]
            if p["value"] is not None and p["end"] == w["end"] and (w["start"] is None or p["start"] == w["start"]):
                expected[f["name"]] = p["value"]
        assert expected
        column = grid.locator("thead th").filter(has=page.get_by_role("button", name=label + " 수익률", exact=False))
        for ascending in (False, True):
            column.get_by_role("button").click()
            expect(column).to_have_attribute("aria-sort", "ascending" if ascending else "descending")
            # The trigger also lists ticker · issuer · sector beneath the name.
            names = rows.locator(".etf-holdings-trigger > span").all_text_contents()
            values = [expected[name] for name in names[:len(expected)]]
            assert values == sorted(expected.values(), reverse=not ascending), (key, ascending)
    for snapshot in [*returns["alternateDates"].values(), returns]:
        picker.select_option(snapshot["asOf"])
        eligible = sum(p["periods"]["week"]["end"] == snapshot["asOf"] and p["periods"]["week"]["value"] is not None
                       for p in snapshot["funds"].values())
        expect(page.locator(".ep-count")).to_contain_text(f"비교 {eligible} / {len(funds)}개")
    f = next(f for f in funds if f.get("latest") and f["latest"]["holdings"])
    page.get_by_role("searchbox", name="순위에서 ETF 검색").fill(f["ticker"])
    expect(rows).to_have_count(1)
    rows.locator(".etf-holdings-trigger").hover()
    popup = page.get_by_role("dialog")
    expect(popup.locator("tbody tr")).to_have_count(len(f["latest"]["holdings"]))
    page.keyboard.press("Escape")
    expect(popup).to_have_count(0)
    open_view(page, "오늘의 핵심")
    page.get_by_text("전체 일별 편입·편출과 필터 보기", exact=True).click()
    expect(page.get_by_role("heading", name="신규 · 비중 확대", exact=True)).to_be_visible()
    check_overlap(page, root)


def check_overlap(page, root):
    periods = json.loads((root / "data/etf-overlap.json").read_bytes())["periods"]
    open_view(page, "운용사 컨센서스")
    page.get_by_text("기존 운용사 공통 조정 상세와 ETF 필터 열기", exact=True).click()
    section = page.locator(".etf-overlap")
    expect(section.get_by_role("heading", level=3)).to_be_visible()
    for key, label in (("day", "하루"), ("week", "1주일"), ("month", "1달")):
        section.get_by_role("button", name=label, exact=True).click()
        expect(section.locator(".overlap-count")).to_contain_text(f"공통 종목 {len(periods[key]['items'])}개")
    codes = lambda key: {item["code"] for item in periods[key]["items"]}
    section.get_by_role("checkbox", name="최근 1주에도 겹친 종목만").check()
    common = codes("week") & codes("month")
    expect(section.locator(".overlap-count")).to_contain_text(f"공통 종목 {len(common)}개")
    if common:
        section.locator(".overlap-open").first.click()
        expect(section.locator(".overlap-evidence")).to_be_visible()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = pw.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM"))
            check(browser.new_page(), f"http://127.0.0.1:{server.server_port}", root)
            browser.close()
        finally:
            server.shutdown()
