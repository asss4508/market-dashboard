"""Run against the local dashboard with Playwright Chromium and synthetic personal data."""

import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def observation(day, institution):
    return {day: {
        "KOSPI": {"institution": institution, "individual": -212345678901},
        "KOSDAQ": {"institution": 2500000000, "individual": -7500000000},
    }}


def select_file(panel, payload):
    panel.locator('input[type=file]').set_input_files({
        "name": "daily.json", "mimeType": "application/json",
        "buffer": json.dumps(payload).encode("utf-8"),
    })


def navigate(page, url):
    page.goto(url + "/#flows", wait_until="networkidle")
    panel = page.locator("article").filter(has=page.get_by_role("heading", name="기관·개인 일별 수급", exact=True))
    daily = page.locator("article").filter(has=page.get_by_role("heading", name="일별 순매수", exact=True))
    expect(panel).to_be_visible()
    return panel, daily.locator(".chart-meta")


def write_local_file(page, payload):
    page.evaluate("""async (values) => {
      const root = await navigator.storage.getDirectory();
      const folder = await root.getDirectoryHandle('test-personal', {create: true});
      const file = await folder.getFileHandle('daily.json', {create: true});
      const writer = await file.createWritable();
      await writer.write(JSON.stringify(values));
      await writer.close();
    }""", payload)


def exercise(browser, url, day):
    context = browser.new_context(service_workers="block", locale="ko-KR")
    # Replace only the native chooser. The returned handle, IndexedDB clone,
    # permission check and subsequent file reads use real Chromium APIs.
    context.add_init_script("""window.showDirectoryPicker = async () =>
        (await navigator.storage.getDirectory()).getDirectoryHandle('test-personal');""")
    requests = []
    sockets = []
    errors = []
    context.on("request", lambda r: requests.append((r.method, r.url, r.post_data, r.headers)))

    def new_page():
        page = context.new_page()
        page.on("websocket", lambda ws: sockets.append(ws.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        return page

    first = observation(day, 1212345678901)
    updated = observation(day, 2323456789012)
    invalid = {day: {"KOSPI": first[day]["KOSPI"]}}
    expected = lambda value: f"{(value + 2500000000) / 1e8:,.2f}"
    page = new_page()
    panel, summary = navigate(page, url)
    select_file(panel, invalid)
    expect(panel.get_by_role("status")).to_contain_text("형식")
    expect(panel.get_by_role("button", name="연결 해제")).to_have_count(0)
    select_file(panel, first)
    expect(panel.get_by_role("status")).to_contain_text("한 번")
    expect(summary).to_contain_text(expected(first[day]["KOSPI"]["institution"]))
    expect(summary).to_contain_text("-2,198.46")
    # Importing a short file must keep the actual plotted archive for both investors.
    page.get_by_role("button", name="ALL", exact=True).click()
    daily = page.locator("article").filter(has=page.get_by_role("heading", name="일별 순매수", exact=True))
    plotted = daily.locator("canvas").evaluate("""canvas => Chart.getChart(canvas).data.datasets
      .filter(line => ['institution_net','individual_net'].includes(line.id))
      .map(line => [line.id, line.raw[0].date, line.raw.at(-1).date, line.raw.length])""")
    data = json.loads((Path(__file__).resolve().parents[1] / "data/dashboard.json").read_bytes())["series"]
    assert len(plotted) == 2
    for key, start, end, count in plotted:
        archive = data[key]["points"]
        dates = {p["date"] for p in archive} | {day}
        assert (start, end, count) == (min(dates), max(dates), len(dates))
    select_file(panel, invalid)
    expect(panel.get_by_role("status")).to_contain_text("형식")
    expect(summary).to_contain_text(expected(first[day]["KOSPI"]["institution"]))
    panel.get_by_role("button", name="연결 해제").click()
    expect(summary).not_to_contain_text("Npay 증권 · 이 기기")

    write_local_file(page, first)
    panel.get_by_role("button", name="개인 수급 폴더 연결").click()
    expect(panel.get_by_role("status")).to_contain_text("폴더 연결됨")
    expect(summary).to_contain_text(expected(first[day]["KOSPI"]["institution"]))
    page.close()
    page = new_page()
    # Simulate an OS directory whose handle survived the browser session but
    # whose permission must be requested again from a user gesture.
    page.add_init_script("""(() => {
      const original = FileSystemDirectoryHandle.prototype.queryPermission;
      let prompt = true;
      FileSystemDirectoryHandle.prototype.queryPermission = function(opts) {
        return prompt ? Promise.resolve('prompt') : original.call(this, opts);
      };
      FileSystemDirectoryHandle.prototype.requestPermission = async function() {
        if (!navigator.userActivation.isActive) throw Error('gesture required');
        if (!window.testGrant) return 'denied';
        prompt = false;
        return 'granted';
      };
      window.showDirectoryPicker = () => { throw Error('unexpected folder chooser'); };
    })()""")
    panel, summary = navigate(page, url)
    allow = panel.get_by_role("button", name="기존 폴더 읽기 허용")
    expect(allow).to_be_visible()
    expect(summary).not_to_contain_text("Npay 증권 · 이 기기")
    allow.click()
    expect(panel.get_by_role("status")).to_contain_text("허용되지 않았습니다")
    page.evaluate("window.testGrant = true")
    allow.click()
    expect(panel.get_by_role("status")).to_contain_text("폴더 연결됨")
    expect(summary).to_contain_text(expected(first[day]["KOSPI"]["institution"]))

    write_local_file(page, updated)
    page.locator("#tab-overview").click()
    page.locator("#tab-flows").click()
    expect(summary).to_contain_text(expected(updated[day]["KOSPI"]["institution"]))
    page.evaluate("""async () => {
      const root = await navigator.storage.getDirectory();
      await (await root.getDirectoryHandle('test-personal')).removeEntry('daily.json');
    }""")
    page.locator("#tab-overview").click()
    page.locator("#tab-flows").click()
    expect(panel.get_by_role("status")).to_contain_text("daily.json을 찾을 수 없습니다")
    write_local_file(page, updated)
    panel.get_by_role("button", name="다시 읽기").click()
    expect(panel.get_by_role("status")).to_contain_text("폴더 연결됨")
    write_local_file(page, invalid)
    page.locator("#tab-overview").click()
    page.locator("#tab-flows").click()
    expect(panel.get_by_role("status")).to_contain_text("마지막으로 읽은")
    expect(summary).to_contain_text(expected(updated[day]["KOSPI"]["institution"]))

    panel.get_by_role("button", name="연결 해제").click()
    expect(panel.get_by_role("button", name="연결 해제")).to_have_count(0)
    write_local_file(page, first)
    panel, summary = navigate(page, url)
    expect(panel.get_by_role("button", name="연결 해제")).to_have_count(0)
    expect(summary).not_to_contain_text("Npay 증권 · 이 기기")
    assert requests
    root = Path(__file__).resolve().parents[1]
    sentinels = ["1212345678901", "2323456789012", "212345678901"]
    for method, request_url, body, headers in requests:
        assert method == "GET" and body is None and urlsplit(request_url).netloc == urlsplit(url).netloc
        assert not urlsplit(request_url).query and "daily.json" not in request_url
        path = urlsplit(request_url).path
        # The Pages packaging step emits the release marker outside the source tree.
        assert path in {"/", "/data/publication.json"} or (root / path.lstrip("/")).is_file()
        assert not any(value in request_url + json.dumps(headers) for value in sentinels)
    assert not sockets and not errors, (sockets, errors)
    context.close()
    print(f"PASS file, invalid input, disconnect, OPFS reconnect/refresh and {len(requests)} local-only requests")


def check_derivatives_folder(browser, url):
    context = browser.new_context()
    context.add_init_script("""window.showDirectoryPicker = async () =>
      (await navigator.storage.getDirectory()).getDirectoryHandle('test-krx', {create:true});""")
    page = context.new_page()
    page.goto(url + "/#derivatives", wait_until="networkidle")
    panel = page.locator("article").filter(has=page.get_by_role("heading", name="개인 KRX 일별 선물·옵션"))
    def write_csv(day):
        csv = ("date,product,scope,session,call_oi,put_oi,call_volume,put_volume,futures_oi,futures_volume,oi_date,oi_timing,source_url\n" +
               day + ",KOSPI200_FUTURES,sample,regular,,,,,32,70,,reported-unspecified,")
        page.evaluate("""async text => {
          const dir = await window.showDirectoryPicker();
          const handle = await dir.getFileHandle('krx-expiry.csv', {create:true});
          const file = await handle.createWritable();
          await file.write(text); await file.close();
        }""", csv)
    write_csv("2020-01-02")
    panel.get_by_role("button", name="KRX 폴더 연결").click()
    expect(panel).to_contain_text("2020-01-02")
    page.reload()
    expect(panel).to_contain_text("2020-01-02")
    write_csv("2020-01-03")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(panel).to_contain_text("2020-01-03")
    panel.get_by_role("button", name="개인 자료 지우기").click()
    expect(panel.get_by_role("table")).to_have_count(0)
    page.reload()
    expect(panel.get_by_role("button", name="KRX 폴더 연결")).to_be_visible()
    expect(panel.get_by_role("table")).to_have_count(0)
    context.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    dashboard = json.loads((root / "data/dashboard.json").read_bytes())
    observed_day = dashboard["series"]["kospi_ecos"]["asOf"]
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM"))
                exercise(browser, f"http://127.0.0.1:{server.server_port}", observed_day)
                check_derivatives_folder(browser, f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
