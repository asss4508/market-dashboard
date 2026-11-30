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


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    records = json.loads((root / "data/us-derivatives.json").read_bytes())
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as p:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with p.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM")) as browser:
                check(browser.new_page(), f"http://127.0.0.1:{server.server_port}", records)
        finally:
            server.shutdown()
