"""Verify both derivatives routes, official snapshot dates, and hourly client reads."""
import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check(page, url, records):
    errors, reads = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda request: reads.append(request.url.rsplit("/", 1)[-1]))
    page.clock.install()
    page.goto(url + "/#us-derivatives")
    panel = page.get_by_role("tabpanel")
    expect(page.get_by_role("tab", name="미국 선물·옵션")).to_have_attribute("aria-selected", "true")
    expect(panel.get_by_role("heading", name="원천 공표와 수집 시각")).to_be_visible()
    table = panel.get_by_role("table", name="미국 파생상품별 공표와 수집 시각")
    rows = table.locator("tbody tr")
    expect(rows).to_have_count(3)
    series = records["series"]
    for row, key in zip(rows.all(), ["spx_options", "sp500_futures", "nasdaq100_futures"]):
        expect(row).to_contain_text(series[key]["asOf"] or "—")
        expect(row.get_by_role("link")).to_have_attribute("href", series[key]["sourceUrl"])
    expect(panel.locator("canvas").first).to_be_visible()
    page.get_by_role("button", name="3M", exact=True).click()
    period = page.locator("#period-label").inner_text()
    expect(page.locator("#period-label")).to_contain_text(max(s["asOf"] for s in series.values() if s["asOf"]))
    market_reads, us_reads = reads.count("dashboard.json"), reads.count("us-derivatives.json")
    with page.expect_request("**/data/dashboard.json"), page.expect_request("**/data/us-derivatives.json"):
        page.clock.fast_forward(61 * 60000)
    page.wait_for_load_state("networkidle")
    assert reads.count("dashboard.json") > market_reads and reads.count("us-derivatives.json") > us_reads
    expect(page.locator("#period-label")).to_have_text(period)
    page.get_by_role("tab", name="한국 선물·옵션").click()
    assert page.url.endswith("#derivatives")
    expect(panel.get_by_role("heading", name="월별 주가지수선물 거래량")).to_be_visible()
    expect(panel.get_by_role("heading", name="원천 공표와 수집 시각")).to_have_count(0)
    page.reload()
    expect(page.get_by_role("tab", name="한국 선물·옵션")).to_have_attribute("aria-selected", "true")
    expect(panel.get_by_role("heading", name="한국 파생상품 공표 현황")).to_be_visible()
    assert not errors, errors


def open_view(page, label):
    """The ETF tab opens on the daily signal view; rankings and overlap live in its sub-views."""
    page.locator(".ei-nav button", has_text=label).click()


def open_overlap(page):
    """The issuer overlap panel sits in a collapsed section of the consensus view."""
    open_view(page, "운용사 컨센서스")
    summary = page.get_by_text("기존 운용사 공통 조정 상세와 ETF 필터 열기", exact=True)
    if not summary.evaluate("node => node.parentElement.open"):
        summary.click()


def check_hourly_etf_and_status(page, url, root):
    files = ["etf-changes.json", "etf-returns.json", "etf-overlap.json"]
    reads = []
    page.on("request", lambda request: reads.append(request.url.rsplit("/", 1)[-1]))
    page.clock.install()
    versions = {"market": "a" * 64, "etf": "b" * 64, "us": "c" * 64}
    page.route("**/data/publication.json", lambda route: route.fulfill(json=versions))
    page.goto(url + "/#etf", wait_until="networkidle")
    open_view(page, "ETF 성과")
    query = page.get_by_role("searchbox", name="순위에서 ETF 검색")
    query.fill("TIME")
    open_overlap(page)
    month = page.locator(".etf-overlap").get_by_role("button", name="1달", exact=True)
    month.click()
    portfolio = json.loads((root / "data/etf-changes.json").read_bytes())
    portfolio["generatedAt"] = "2025-03-01T00:01:02Z"
    page.route("**/data/etf-changes.json", lambda route: route.fulfill(json=portfolio))
    versions["etf"] = "d" * 64
    page.clock.fast_forward(2 * 60000)
    # The refreshed artifact re-renders the open sub-view; user choices in every sub-view survive.
    expect(month).to_have_attribute("aria-pressed", "true")
    open_view(page, "오늘의 핵심")
    expect(page.locator(".etf-overview .card-head")).to_contain_text("2025. 03. 01.")
    open_view(page, "ETF 성과")
    expect(query).to_have_value("TIME")
    assert all(reads.count(name) >= 2 for name in files)
    page.get_by_role("tab", name="백테스트").click()
    page.get_by_role("button", name="데이터 상태", exact=True).click()
    where = page.get_by_role("searchbox", name="지표 검색")
    where.fill("코스피")
    availability = {"schemaVersion": 1, "status": "missing", "message": "fixture: refreshed availability"}
    # Market files are requested with a ?v=<publication version> query.
    page.route("**/data/intraday-status.json*", lambda route: route.fulfill(json=availability))
    page.clock.fast_forward(61 * 60000)
    expect(page.get_by_role("dialog")).to_contain_text(availability["message"])
    expect(where).to_have_value("코스피")
    page.get_by_role("button", name="닫기", exact=True).click()
    before = reads.count(files[0])
    page.get_by_role("tab", name="ETF 변화").click()
    page.wait_for_load_state("networkidle")
    assert reads.count(files[0]) == before + 1
    expect(query).to_have_value("TIME")
    open_overlap(page)
    expect(month).to_have_attribute("aria-pressed", "true")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    records = json.loads((root / "data/us-derivatives.json").read_bytes())
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as p:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with p.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM")) as browser:
                url = f"http://127.0.0.1:{server.server_port}"
                check(browser.new_page(), url, records)
                check_hourly_etf_and_status(browser.new_page(), url, root)
        finally:
            server.shutdown()
