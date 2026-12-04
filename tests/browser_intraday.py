"""Exercise the overview with its external chart blocked, or with --live to check the provider."""
import functools
import json
import os
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.sync_api import expect, sync_playwright


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def exercise(browser, url, live):
    page = browser.new_page(viewport={"width": 390, "height": 844}, locale="ko-KR")
    provider_reads = []
    page.on("request", lambda r: provider_reads.append(r.url) if "tradingview" in r.url else None)
    if not live:
        page.route("https://www.tradingview-widget.com/**", lambda route: route.abort())
    page.goto(url + "/#overview")
    panel = page.locator("#intraday-panel")
    expect(panel).to_be_visible()
    expect(page.locator("#view")).to_have_attribute("aria-busy", "false", timeout=30000)
    assert not provider_reads
    for name, symbol in (("코스피 장중 차트", "KRX:KOSPI"), ("코스닥 장중 차트", "KRX:KOSDAQ")):
        link = panel.get_by_role("link", name=name)
        href = link.get_attribute("href")
        assert parse_qs(urlsplit(href).query) == {"symbol": [symbol], "interval": ["5"]}
        expect(link).to_have_attribute("target", "_blank")
        if live:
            chart = browser.new_page()
            assert chart.goto(href, wait_until="domcontentloaded", timeout=45000).ok
            expect(chart.get_by_text(symbol.split(":")[1], exact=True).filter(visible=True).first).to_be_visible(timeout=30000)
            print("Provider chart:", symbol, flush=True)
            chart.close()
    panel.locator("summary").click()
    frame = panel.locator("iframe")
    expect(frame).to_be_visible()
    config = json.loads(unquote(urlsplit(frame.get_attribute("src")).fragment))
    assert (config["symbol"], config["interval"], config["timezone"]) == ("FX_IDC:USDKRW", "5", "Asia/Seoul")
    expect(panel.get_by_role("link", name="USDKRW 차트")).to_be_visible()
    if live:
        widget = frame.content_frame
        expect(widget.get_by_text("ICE", exact=True).first).to_be_attached(timeout=45000)
        expect(widget.get_by_role("radio", name=re.compile(r"^5\s*분$"))).to_be_checked()
        expect(widget.get_by_role("region").first).to_contain_text(re.compile(r"\d[\d,]*\.\d{2}"))
        expect(widget.locator("canvas").filter(visible=True).first).to_be_visible()
        print("Provider widget: ICE, 5-minute USD/KRW", flush=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="3M", exact=True).click()
    expect(frame).to_be_visible()
    page.get_by_role("tab", name="투자자 수급", exact=True).click()
    expect(panel).to_be_hidden()
    expect(frame).to_have_count(0)
    page.get_by_role("tab", name="전체 개요", exact=True).click()
    expect(panel).to_be_visible()
    expect(frame).to_have_count(0)
    page.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    handler = functools.partial(QuietHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as runner:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with runner.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM")) as browser:
                exercise(browser, f"http://127.0.0.1:{server.server_port}", "--live" in sys.argv)
        finally:
            server.shutdown()
