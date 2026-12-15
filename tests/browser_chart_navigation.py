"""Exercise real chart gestures. Requires Playwright and Chromium."""

import functools
import csv
import os
import threading
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def span(window):
    return (date.fromisoformat(window[1]) - date.fromisoformat(window[0])).days


def exercise(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    card = page.locator(".hero-chart").first
    canvas = card.locator("canvas").first
    canvas.scroll_into_view_if_needed()
    bounds = canvas.bounding_box()
    x = bounds["x"] + bounds["width"] * .52
    y = bounds["y"] + bounds["height"] * .55
    label = page.locator("#period-label")

    def window():
        return label.inner_text().split(" ~ ")

    def drag(offset):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + offset, y, steps=5)
        page.mouse.up()
        return window()

    page.mouse.click(x, y)
    initial = window()
    page.mouse.wheel(0, -220)
    page.wait_for_function("(previous) => document.querySelector('#period-label').textContent !== previous",
                           arg=" ~ ".join(initial))
    zoomed = window()
    later = drag(-75)
    earlier = drag(110)
    assert span(zoomed) < span(initial)
    assert earlier[0] < later[0] and zoomed[0] < later[0]
    latest = card.get_by_role("button", name="최신으로")
    latest.click()
    end = window()
    assert latest.is_disabled()
    assert span(zoomed) == span(earlier) == span(later) == span(end)
    card.get_by_role("button", name="구간 선택").click()
    selected = drag(150)
    assert span(selected) < span(end)
    canvas.focus()
    page.keyboard.press("End")
    assert window()[1] == end[1] and span(window()) == span(selected)
    page.keyboard.press("Home")
    full = window()
    canvas.hover()
    y_at_limit = page.evaluate("window.scrollY")
    page.mouse.wheel(0, 640)
    page.wait_for_timeout(200)
    assert window() == full and page.evaluate("window.scrollY") == y_at_limit
    page.keyboard.press("Escape")
    page.mouse.wheel(0, 320)
    page.wait_for_function("(y) => window.scrollY > y", arg=y_at_limit)
    assert not errors, errors
    print("PASS", initial, zoomed, later, earlier, end, selected)


def exercise_summary(page):
    """Same observed values must drive the plot, the header and CSV, even without Chart.js."""
    for chart_available in (True, False):
        page.evaluate("""async (chartAvailable) => {
          const { chartCard } = await import('./ui/charts.mjs');
          if (!chartAvailable) window.Chart = undefined;
          const make = (id, values) => ({id, label:id, unit:'원', points:values.map(
            ([day,value]) => ({date:'2026-11-' + day,value}))});
          const lines = [make('A', [[10,1000],[11,10],[12,20],[13,30],[14,2000]]),
            make('B', [[10,50],[11,5],[12,null]]), make('C', [[10,90]])];
          lines[0].source = {name:'FRED',url:'https://fred.stlouisfed.org/series/DGS2'};
          lines[0].deliverySources = {treasury:{name:'Treasury',url:'https://home.treasury.gov/'}};
          lines[0].points[3].deliverySource = 'treasury';
          const range={from:'2026-11-11',to:'2026-11-13'};
          for (const mode of ['indexed','cumulative']) {
            const card=chartCard({key:'test-'+mode,title:'Test', lines:lines.map(
              (line) => ({...line,cumulative:mode==='cumulative'}))},
              {view:{range,indexed:mode==='indexed'},dialog:null});
            card.dataset.testMode=mode;
            document.body.append(card);
          }
        }""", chart_available)
        card = page.locator('[data-test-mode="indexed"]').last
        summary = card.locator(".chart-meta")
        assert "300 지수" in summary.inner_text()
        assert summary.get_by_role("link", name="Treasury").get_attribute("href") == "https://home.treasury.gov/"
        if chart_available:
            canvas = card.locator("canvas").first
            canvas.focus()
            canvas.press("ArrowRight")
            # The readout is redrawn on the next animation frame, so wait for it instead of reading once.
            expect(card.locator(".chart-readout")).to_contain_text("Treasury")
            canvas.press("ArrowLeft")
            expect(card.locator(".chart-readout")).to_contain_text("FRED")
        assert "차트 마지막 날 자료 없음" in summary.inner_text()
        assert "구간 자료 없음 · 이전 관측 2026-11-10" in summary.inner_text()
        assert card.locator("canvas").is_visible() == chart_available
        cumulative = page.locator('[data-test-mode="cumulative"]').last
        assert "60원" in cumulative.locator(".chart-meta").inner_text().replace(" ", "")
        for target, expected in ((card, "300"), (cumulative, "60")):
            with page.expect_download() as result:
                target.get_by_role("button", name="CSV", exact=True).click()
            with Path(result.value.path()).open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.reader(file))
            assert rows[-1] == ["2026-11-13", expected, "", ""], rows
            assert ("=100" if target == card else "누계") in rows[0][1]


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM"))
                page = browser.new_page(viewport={"width": 1450, "height": 970})
                page.goto(f"http://127.0.0.1:{server.server_port}", wait_until="networkidle")
                exercise(page)
                exercise_summary(page)
                browser.close()
        finally:
            server.shutdown()
