"""Exercise the holdings popup with the site's actual baskets in Chromium."""
import functools
import json
import os
import threading
from decimal import Decimal, ROUND_HALF_UP
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


class Fixture(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/test-holdings":
            return super().do_GET()
        body = b"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<link rel=stylesheet href="/style.css"><link rel=stylesheet href="/ui/etf-holdings.css">
<div id=names></div><button id=outside>Outside</button><script type=module>
import {holdingsTrigger} from '/ui/etf-holdings.mjs';
const {etfs} = await (await fetch('/data/etf-changes.json')).json();
const names = document.querySelector('#names');
for (const fund of etfs) {
  const row = document.createElement('div');
  row.append(holdingsTrigger(fund));
  names.append(row);
}
</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def exercise(browser, url, funds):
    managers = json.loads((ROOT / "data/etf-managers.json").read_bytes())["funds"]
    page = browser.new_page(viewport={"width": 1200, "height": 760})
    page.goto(url)
    popup = page.get_by_role("dialog")
    chosen = next(f for f in funds if f.get("latest") and any(r["weightPct"] is None for r in f["latest"]["holdings"]))
    trigger = page.get_by_role("button", name=chosen["name"] + " 구성종목", exact=True)
    trigger.hover()
    expect(popup).to_be_visible()
    rows = popup.locator("tbody tr")
    holdings = chosen["latest"]["holdings"]
    expect(rows).to_have_count(len(holdings))
    assert rows.last.locator("td").last.inner_text() == "미공표"
    values = [float(t.rstrip("%").replace(",", "")) for t in rows.locator(".etf-holdings-weight").all_text_contents() if t != "미공표"]
    assert values == sorted([float(Decimal(str(h["weightPct"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
                             for h in holdings if h["weightPct"] is not None], reverse=True)
    popup.locator(".etf-holdings-scroll").hover()
    page.mouse.wheel(0, 900)
    page.wait_for_timeout(400)
    expect(popup).to_be_visible()
    assert popup.locator(".etf-holdings-scroll").evaluate("node => node.scrollTop > 0")
    page.keyboard.press("Escape")
    expect(popup).to_have_count(0)
    trigger.focus()
    expect(popup).to_be_visible()
    page.keyboard.press("ArrowDown")
    expect(popup.locator(".etf-holdings-scroll")).to_be_focused()
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(popup).to_have_count(0)
    for fund in funds:
        page.get_by_role("button", name=fund["name"] + " 구성종목", exact=True).locator("small").hover()
        record = managers[fund["ticker"]]
        deputy = record["deputy"]
        expect(popup.locator("dd")).to_have_text([" · ".join(record["lead"]),
            " · ".join(deputy) if deputy else "미지정" if deputy == [] else "공시에서 확인되지 않음"])
        expect(popup.get_by_role("link", name="운용인력 공시 원문")).to_have_attribute("href", record["url"])
        if fund.get("latest"):
            expect(popup.locator("tbody tr")).to_have_count(len(fund["latest"]["holdings"]))
        else:
            expect(popup.get_by_role("link", name="운용사 공시 원문")).to_have_attribute("href", fund["sourceUrl"])
            expect(popup.locator("table")).to_have_count(0)
    page.close()
    phone = browser.new_page(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
    phone.goto(url)
    phone.get_by_role("button", name=chosen["name"] + " 구성종목", exact=True).tap()
    panel = phone.get_by_role("dialog")
    expect(panel).to_be_visible()
    bounds = panel.bounding_box()
    assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= 360
    panel.get_by_role("button").tap()
    expect(panel).to_have_count(0)
    phone.close()


if __name__ == "__main__":
    funds = json.loads((ROOT / "data/etf-changes.json").read_bytes())["etfs"]
    with ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Fixture, directory=str(ROOT))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM"))
                exercise(browser, f"http://127.0.0.1:{server.server_port}/test-holdings", funds)
                browser.close()
        finally:
            server.shutdown()
    print(f"Verified {len(funds)} ETF holdings triggers, hover, scroll, keyboard and touch.")
