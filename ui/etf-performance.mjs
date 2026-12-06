import { create, direction, sourceLink } from "./dom.mjs";
import { etfPercent } from "./etf-format.mjs";

const periods = { week: "1주", month: "1개월", year: "1년", ytd: "올해", year2026: "2026년", inception: "상장 이후" };
const byName = (a, b) => a.name.localeCompare(b.name, "ko") || a.ticker.localeCompare(b.ticker);
const fmt = value => etfPercent(value, "%", true);
const iso = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);

const periodValue = (data, fund, key) => data?.funds?.[fund.ticker]?.periods?.[key];

function measured(p) {
  return Number.isFinite(p?.value) && iso(p.start) && iso(p.end) && p.start <= p.end;
}

const missingReason = {
  not_listed: "기준일 상장 전", missing_nav: "기준가 미확인", missing_listing: "상장일 미확인", source_error: "수집 자료 없음",
  nav_break: "기준가 급변 확인 중",
};

// Select the common observation window once for the entire universe. A filter
// can change the ranked peers, but must never change which dates are compared.
export function comparisonWindow(data, key) {
  const window = data?.windows?.[key];
  if (!window || !iso(window.end) || (key !== "inception" && !iso(window.start))) return null;
  if (key === "year2026" && data.asOf > "2026-12-31") {
    if (!window.end.startsWith("2026-")) return null;
  } else if (window.end !== data.asOf) return null;
  return window;
}

export function rankedPeriod(funds, data, key, window) {
  const ordered = [];
  for (const fund of funds) {
    const p = periodValue(data, fund, key);
    const row = data?.funds?.[fund.ticker];
    if (!window || !measured(p) || !iso(row?.asOf) || row.asOf > data.asOf || p.end !== window.end ||
        (window.start && p.start !== window.start)) continue;
    const historical = key === "year2026" && window.end < data.asOf;
    if (historical ? row.asOf < window.end : row.asOf !== window.end) continue;
    if (row.status && !["current", "cached"].includes(row.status) && !(historical && row.status === "delayed")) continue;
    ordered.push({ fund, value: p.value });
  }
  ordered.sort((a, b) => b.value - a.value || byName(a.fund, b.fund));
  const ranks = new Map();
  let previous = null, rank = 0;
  for (const [i, row] of ordered.entries()) {
    if (row.value !== previous) rank = i + 1;
    ranks.set(row.fund.ticker, rank);
    previous = row.value;
  }
  return { ordered, ranks };
}

function median(samples) {
  const sorted = [...samples].sort((a, b) => a - b), n = sorted.length, mid = Math.floor(n / 2);
  return n % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export function issuerMedians(ordered) {
  const groups = new Map();
  for (const { fund, value } of ordered) {
    if (!fund.issuer) continue;
    if (!groups.has(fund.issuer)) groups.set(fund.issuer, []);
    groups.get(fund.issuer).push(value);
  }
  return [...groups].map(([name, samples]) => {
    return { name, count: samples.length, value: median(samples) };
  }).sort((a, b) => b.value - a.value || a.name.localeCompare(b.name, "ko"));
}

const selected = { key: "week", ascending: false, query: "", sector: "", issuer: "", asOf: "" };

export function renderEtfPerformance(funds, base, holdingPreview, loadError) {
  const dates = new Map();
  if (iso(base?.asOf)) dates.set(base.asOf, base);
  for (const [day, snapshot] of Object.entries(base?.alternateDates || {})) {
    if (iso(day) && day === snapshot?.asOf && day !== base.asOf && snapshot.funds && snapshot.windows) dates.set(day, snapshot);
  }
  const latestRankedDate = [...dates.keys()].sort().reverse().find(day => {
    const snapshot = dates.get(day);
    return rankedPeriod(funds, snapshot, "week", comparisonWindow(snapshot, "week")).ordered.length > 0;
  }) || base?.asOf || "";
  if (!selected.pinnedDate || !dates.has(selected.asOf)) {
    selected.asOf = latestRankedDate;
    selected.pinnedDate = false;
  }
  const keys = ["week", "month", "year", ...(base?.marketSession > "2026-12-31" ? ["ytd"] : []), "year2026", "inception"];
  if (!keys.includes(selected.key)) selected.key = "week";
  const source = base?.source;
  const datePicker = create("select", { "aria-label": "수익률 비교일" });
  for (const [day, snapshot] of [...dates].sort((a, b) => b[0].localeCompare(a[0]))) {
    const available = funds.filter(f => {
      const r = snapshot.funds?.[f.ticker];
      return r?.asOf === day && ["current", "cached"].includes(r.status);
    }).length;
    const label = [day, day === base.asOf && "공통 비교일", day === base.marketSession && "최근 시장 거래일",
      available + "/" + funds.length + "개"].filter(Boolean).join(" · ");
    datePicker.append(create("option", { value: day, text: label }));
  }
  datePicker.value = selected.asOf;
  datePicker.onchange = () => { selected.asOf = datePicker.value; selected.pinnedDate = selected.asOf !== latestRankedDate; update(); };
  const heading = create("div", { className: "ep-heading" }, create("div", {},
    create("h3", { text: "ETF 수익률 순위" }),
    create("p", { className: "meta", text: "분배금을 제외한 기준가격(NAV) 등락률입니다. ETF 또는 운용사 이름에 마우스를 올리면 운용역과 구성종목을 볼 수 있습니다." })),
    dates.size > 1 ? create("label", { className: "ep-asof" }, "수익률 비교일 ", datePicker) :
      base?.asOf && create("span", { className: "ep-asof", text: "수익률 비교일 " + base.asOf }));
  const search = create("input", { type: "search", value: selected.query, placeholder: "ETF 이름 · 종목코드", "aria-label": "순위에서 ETF 검색" });
  function facet(key, label) {
    const select = create("select", { "aria-label": label }, create("option", { value: "", text: label + " 전체" }),
      [...new Set(funds.map(f => f[key]).filter(Boolean))].sort((a,b) => a.localeCompare(b, "ko"))
        .map(value => create("option", { value, text: value })));
    select.value = selected[key];
    select.onchange = () => { selected[key] = select.value; update(); };
    return select;
  }
  const insights = create("div", { className: "ep-insights" });
  const count = create("span", { className: "ep-count", role: "status" });
  const body = create("tbody");
  const managerList = create("div", { className: "ep-managers" });
  const issuerDetails = create("details", { className: "ep-manager-details" },
    create("summary", { text: "운용사별 수익률 중앙값 보기" }), managerList);
  const buttons = new Map();
  const headers = keys.map(key => {
    const button = create("button", { type: "button" });
    const cell = create("th", { scope: "col" }, button);
    buttons.set(key, { cell, button });
    button.onclick = () => {
      selected.ascending = selected.key === key ? !selected.ascending : false;
      selected.key = key;
      update();
    };
    return cell;
  });
  const grid = create("div", { className: "ep-scroll", tabindex: "0", role: "region", "aria-label": "ETF 기간별 수익률 비교표" },
    create("table", { className: "ep-table", "aria-label": "ETF별 기간 수익률과 순위" },
      create("thead", {}, create("tr", {}, create("th", { scope: "col", text: "ETF · 운용사" }), headers,
        create("th", { scope: "col", className: "ep-remarks", text: "비고" }))), body));
  const basis = typeof base?.basisLabel === "string" ? base.basisLabel : "분배금을 더하지 않은 1좌당 기준가격(NAV) 등락률";
  const notes = create("p", { className: "ep-note" }, [basis + ".", base?.marketSession && "최근 시장 거래일은 " + base.marketSession + "입니다. 공통 비교일은 최근 세 거래일 중 기준가가 확인된 ETF가 가장 많은 날입니다.",
    "순위는 검색·필터에 포함된 ETF를 기준으로 계산합니다.",
    "1주·1개월·1년은 최근 기간, 2026년은 전년 마지막 거래일부터입니다. 상장 이후는 첫날 NAV 대비 누적 수익률로 상품마다 투자 기간이 다릅니다."].filter(Boolean).join(" "),
    source?.url && [" ", sourceLink(source.name || "수익률 출처", source.url)]);
  const filter = create("div", { className: "ep-filters" }, search, facet("sector", "산업·테마"), facet("issuer", "운용사"), count);
  const card = create("article", { className: "card span-12 etf-performance" }, heading, filter, insights, grid, issuerDetails, notes);
  search.oninput = () => { selected.query = search.value; update(); };
  function update() {
    const data = dates.get(selected.asOf);
    const windows = Object.fromEntries(keys.map(key => [key, comparisonWindow(data, key)]));
    const query = selected.query.trim().toLocaleLowerCase("ko").replace(/\s+/g, "");
    const visible = funds.filter(f => (!selected.sector || f.sector === selected.sector) && (!selected.issuer || f.issuer === selected.issuer)
      && [f.name, f.ticker, f.brand].some(s => String(s || "").toLocaleLowerCase("ko").replace(/\s+/g, "").includes(query)));
    const periodsRanked = Object.fromEntries(keys.map(key => [key, rankedPeriod(visible, data, key, windows[key])]));
    const key = selected.key, { ordered, ranks } = periodsRanked[key];
    const rankedFunds = [...ordered].sort((a,b) => (selected.ascending ? a.value - b.value : b.value - a.value) || byName(a.fund,b.fund)).map(x => x.fund);
    const orderedFunds = [...rankedFunds, ...visible.filter(f => !ranks.has(f.ticker)).sort(byName)];
    count.textContent = periods[key] + " 비교 " + ordered.length + " / " + visible.length + "개";
    for (const [k, { cell, button }] of buttons) {
      if (k === key) cell.setAttribute("aria-sort", selected.ascending ? "ascending" : "descending");
      else cell.removeAttribute("aria-sort");
      button.replaceChildren(periods[k], create("span", { "aria-hidden": "true", text: k === key ? (selected.ascending ? " ↑" : " ↓") : " ↕" }));
      button.setAttribute("aria-label", periods[k] + " 수익률 " + (k === key && !selected.ascending ? "오름차순" : "내림차순") + " 정렬");
      const w = windows[k];
      button.title = w ? (w.start || "각 ETF 상장일") + " ~ " + w.end : "비교 기준 대기";
    }
    body.replaceChildren(...orderedFunds.map(fund => {
      const record = data?.funds?.[fund.ticker];
      const sourceUrl = record?.sourceUrl || base?.funds?.[fund.ticker]?.sourceUrl;
      const remarks = create("td", { className: "ep-remarks" },
        sourceUrl && create("small", {}, sourceLink("기준가 원문", sourceUrl)),
        record?.status === "cached" && create("small", { text: "보관 수익률 · " + record.asOf + " 기준" }),
        record?.status === "delayed" && create("small", { text: "별도 관측일 · " + record.asOf }));
      const values = keys.map(k => {
        const p = periodValue(data, fund, k), rank = periodsRanked[k].ranks.get(fund.ticker);
        return create("td", { className: k === key ? "ep-active" : "",
          title: measured(p) ? p.start + " ~ " + p.end : missingReason[p?.reason] || "해당 기간의 수익률 자료 없음" },
          measured(p) ? create("strong", { className: direction(p.value), text: fmt(p.value) }) : create("span", { className: "ep-na", text: "—", "aria-label": "자료 없음" }),
          create("small", { text: measured(p) ? (rank ? rank + "위" : "순위 제외") : missingReason[p?.reason] || "" }));
      });
      return create("tr", {}, create("th", { scope: "row" }, holdingPreview(fund)), values, remarks);
    }));
    if (!visible.length) body.append(create("tr", {}, create("td", { colspan: keys.length + 2, text: "검색 조건에 맞는 ETF가 없습니다." })));
    const managers = issuerMedians(ordered), leader = ordered[0], manager = managers[0];
    issuerDetails.hidden = !managers.length || key === "inception";
    managerList.replaceChildren(...managers.map(m => create("div", {}, create("span", { text: m.name }),
      create("strong", { className: direction(m.value), text: fmt(m.value) }), create("small", { text: m.count + "개 ETF" }))),
      create("p", { className: "meta", text: "표에 포함된 ETF별 수익률의 중앙값입니다. 표본 수와 산업 구성이 운용사마다 다릅니다." }));
    if (!leader) {
      insights.replaceChildren(create("p", { className: "meta", text: loadError ? "수익률 파일을 불러오지 못했습니다. ETF 탭을 다시 열면 재시도합니다." : visible.length ? "해당 기간에 비교할 수 있는 수익률이 없습니다. ETF 이름에서 보유종목을 확인할 수 있습니다." : "다른 이름이나 산업을 선택해 보세요." }));
      return;
    }
    const tiedFunds = ordered.filter(row => row.value === leader.value);
    const peers = ordered.filter(row => row.fund.sector === leader.fund.sector && row.fund.ticker !== leader.fund.ticker);
    const relative = peers.length && key !== "inception" ?
      "같은 테마의 다른 ETF " + peers.length + "개 중앙값 대비 " + etfPercent(leader.value - median(peers.map(row => row.value)), "%p", true) :
      leader.fund.sector || "";
    const otherKey = key === "week" ? "month" : "week";
    const otherRank = periodsRanked[otherKey].ranks.get(leader.fund.ticker);
    const crossPeriod = otherRank ? periods[otherKey] + " 성과 " + periodsRanked[otherKey].ordered.length + "개 중 " + otherRank + "위" : "";
    const tile = (title, name, value, detail) => create("div", { className: "ep-insight" },
      create("span", { className: "ep-caption", text: title }), create("p", {}, create("strong", { text: name }),
        create("b", { className: direction(value), text: fmt(value) })), create("small", { text: detail }));
    const leadLabel = rows => rows[0] + (rows.length > 1 ? " 외 " + (rows.length - 1) + "곳 공동" : "");
    insights.replaceChildren(tile(periods[key] + " 수익률 1위", leader.fund.name, leader.value,
      (tiedFunds.length > 1 ? "공동 1위 " + tiedFunds.length + "개 · " : "") +
      [relative, crossPeriod].filter(Boolean).join(" · ")));
    if (manager && key !== "inception") insights.append(tile("운용사 중앙값 1위", leadLabel(managers.filter(m => m.value === manager.value).map(m => m.name)),
      manager.value, manager.count + "개 ETF 기준 · 비교 대상 운용사 " + managers.length + "곳"));
  }
  update();
  return card;
}
