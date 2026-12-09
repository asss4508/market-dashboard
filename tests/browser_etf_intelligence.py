"""Exercise the ETF intelligence views with the site's published artifacts."""
import functools
import json
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def run(browser, url):
    intel = json.loads((ROOT / "data/etf-intelligence.json").read_bytes())
    page = browser.new_page(viewport={"width": 1300, "height": 900})
    problems = []
    page.on("pageerror", lambda exc: problems.append(str(exc)))
    page.goto(url + "/#etf")
    daily = page.get_by_role("table", name="오늘의 우선 검토 종목")
    expect(daily).to_be_visible(timeout=60000)
    rows = daily.locator("tbody tr")
    assert 0 < rows.count() <= 20
    expect(daily.get_by_role("columnheader", name="1일 방향 확산도 · 참여/관측")).to_be_visible()
    for row, signal in zip(rows.all(), intel["signals"], strict=True):
        vote = intel["stocks"][signal["code"]]["windows"]["1"]
        expected = round(100 * (len(vote["inc"]) - len(vote["dec"])) / intel["coverage"]["trackedActiveIssuers"], 2)
        score = row.locator(".ei-tag").inner_text().removesuffix("점").replace("−", "-")
        assert float(score) == expected
    name = rows.first.get_by_role("button").inner_text()
    rows.first.get_by_role("button").click()
    expect(page.get_by_role("heading", name="ETF별 보유 비중")).to_be_visible()
    expect(page.locator(".ei-content h3").first).to_contain_text(name)
    search = page.get_by_role("searchbox", name="보유 종목 검색")
    search.fill("290550")
    search.press("Enter")
    expect(page.locator(".ei-content h3").first).to_contain_text("디케이티")
    nav = page.get_by_role("navigation", name="ETF 분석 메뉴")
    for key, label in [
        ("sector", "산업별 ETF 순설정"), ("consensus", "운용사 방향 확산도"),
        ("manager", "운용사·운용역별 포트폴리오"), ("performance", "ETF 수익률 순위"),
        ("backtest", "편입·편출 이후 수익률"),
    ]:
        nav.locator(f'[data-view="{key}"]').click()
        expect(page.get_by_role("heading", name=label, exact=True)).to_be_visible()
        if key == "performance":
            funds = json.loads((ROOT / "data/etf-capital.json").read_bytes())["funds"]
            grid = page.get_by_role("table", name="상품별 AUM과 벤치마크")
            column = grid.get_by_role("columnheader").filter(has=page.get_by_role("button", name="AUM", exact=False))
            for direction in ("descending", "ascending", "descending"):
                expect(column).to_have_attribute("aria-sort", direction)
                values = []
                for meta in grid.locator("tbody .etf-holdings-trigger small").all_text_contents():
                    fund = funds[meta.split(" · ")[0]]
                    values.append(next((r["aumKrw"] for r in fund["history"] if r["date"] == fund["asOf"]), None))
                assert len(values) == len(funds)
                known = sorted((v for v in values if v is not None), reverse=direction=="descending")
                assert values == known + [None] * (len(values) - len(known))
                column.get_by_role("button").press("Enter")
            benchmarks = [fund["benchmark"]["name"] for fund in funds.values() if fund.get("benchmark")]
            if benchmarks:
                expect(page.get_by_role("table", name="상품별 AUM과 벤치마크")).to_contain_text(benchmarks[0])
        if key == "sector":
            source = json.loads((ROOT / "data/etf-capital.json").read_bytes())["funds"].values()
            if any(fund["asOf"] for fund in source):
                expect(page.get_by_role("table", name="테마별 ETF 순자산", exact=True)).to_be_visible()
            flow_days = {row["date"] for fund in source for row in fund.get("history", []) if row.get("netCreationKrw") is not None}
            selectable = set(page.get_by_label("산업별 자금 기준일").locator("option").all_text_contents())
            if flow_days & selectable:
                page.get_by_label("산업별 자금 기준일").select_option(max(flow_days & selectable))
                expect(page.get_by_role("table", name="ETF 테마별 순설정 추정액")).to_be_visible()
        if key == "manager":
            aliases = intel["securityAliases"]
            funds = json.loads((ROOT / "data/etf-changes.json").read_bytes())["etfs"]
            selector = page.get_by_label("추적 운용사")
            expect(selector).to_have_value("")
            expect(selector.locator("option")).to_have_count(len({f["issuer"] for f in funds}) + 1)
            portfolio = page.get_by_role("table", name="운용사 및 운용역별 상품")
            expect(portfolio.locator("tbody tr")).to_have_count(len(funds))
            person = page.get_by_label("운용인력", exact=True)
            employer, name = json.loads(person.locator("optgroup option").first.get_attribute("value"))
            person.select_option(person.locator("optgroup option").first.get_attribute("value"))
            for row in portfolio.locator("tbody tr").all():
                expect(row.locator("td").nth(1)).to_have_text(employer)
                expect(row).to_contain_text(name)
            person.select_option("")
            for fund in funds:
                latest, previous = fund.get("latest") or {}, fund.get("previous") or {}
                if latest.get("date") != intel["asOf"] or not previous.get("complete"):
                    continue
                holdings = sorted((h for h in latest["holdings"] if h["assetType"] == "security" and
                                   h.get("weightPct") is not None), key=lambda h: -h["weightPct"])[:3]
                hit = next((h for h in holdings if h["code"] in aliases), None)
                if hit:
                    code = aliases[hit["code"]]
                    prior = next((h for h in previous["holdings"] if aliases.get(h["code"], h["code"]) == code), None)
                    if not prior or prior.get("weightPct") is None:
                        continue
                    page.get_by_label("추적 운용사").select_option(fund["issuer"])
                    row = page.get_by_role("table", name="상품별 운용 집중도").get_by_role("row").filter(has_text=fund["name"])
                    row.get_by_role("button", name=hit["name"], exact=True).click()
                    expect(page.locator(".ei-content h3").first).to_contain_text(code)
                    row = page.get_by_role("table", name="종목별 현재 보유 공시").get_by_role("row").filter(has_text=fund["name"])
                    displayed = row.get_by_role("cell").nth(2).inner_text().replace("−", "-").removesuffix("%p")
                    assert abs(float(displayed) - (hit["weightPct"] - prior["weightPct"])) <= 0.00501
                    break
    nav.locator('[data-view="daily"]').click()
    page.get_by_text("전체 일별 편입·편출과 필터 보기", exact=True).click()
    expect(page.get_by_role("heading", name="신규 · 비중 확대")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert not problems, problems
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=ROOT)) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch(executable_path=os.getenv("CHART_TEST_CHROMIUM"))
                run(browser, f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
    print("Checked seven ETF views, signal drilldown, stock search, archive and mobile width.")
