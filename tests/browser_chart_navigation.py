"""Exercise real chart gestures. Requires Playwright and Chromium."""

import functools
import os
import threading
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright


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
    assert not errors, errors
    print("PASS", initial, zoomed, later, earlier, end, selected)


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
                browser.close()
        finally:
            server.shutdown()
