import { create, direction, empty, quantity, signed, table, valid } from "./dom.mjs";
import { etfPercent } from "./etf-format.mjs";

const periods = { day: "하루", week: "1주일", month: "1달" };
const normalize = value => String(value ?? "").normalize("NFKC").toLocaleLowerCase("ko").replace(/\s+/g, "");
const compareName = (a, b) => a.localeCompare(b, "ko");

export function selectedOverlap(period, selected, search = "") {
  const funds = new Map(selected.filter(f => f.strategy === "액티브" && f.issuer).map(f => [f.ticker, f]));
  const coverage = (period?.coverage || []).filter(row => funds.has(row.ticker));
  const items = [];
  for (const item of period?.items || []) {
    if (![item.name, item.code].some(value => normalize(value).includes(normalize(search)))) continue;
    const byIssuer = new Map();
    for (const change of item.funds || []) {
      const fund = funds.get(change.ticker);
      if (!fund || !(change.increases > 0 || change.decreases > 0)) continue;
      if (!byIssuer.has(fund.issuer)) byIssuer.set(fund.issuer, []);
      byIssuer.get(fund.issuer).push({ fund, change });
    }
    if (byIssuer.size < 2) continue;
    const groups = { increase: [], decrease: [], mixed: [] };
    for (const issuer of [...byIssuer.keys()].sort(compareName)) {
      const rows = byIssuer.get(issuer);
      const up = rows.some(r => r.change.increases > 0), down = rows.some(r => r.change.decreases > 0);
      groups[up && down ? "mixed" : up ? "increase" : "decrease"].push(issuer);
    }
    items.push({ code: item.code, name: item.name, byIssuer, groups });
  }
  items.sort((a, b) => b.byIssuer.size - a.byIssuer.size || compareName(a.name || a.code, b.name || b.code) || compareName(a.code, b.code));
  return { items, coverage, funds };
}

const pair = (from, to, unit) => [from,to].map(v => {
  if (!valid(v)) return "—";
  return unit ? etfPercent(v) : quantity(v);
}).join(" → ");
const changeCell = (delta, unit) => create("strong", {
  className: valid(delta) ? direction(delta) : "", text: !valid(delta) ? "—" : unit ? etfPercent(delta, unit, true) : signed(delta),
});
const observedCell = (from, to, delta, unit) => create("span", {},
  changeCell(delta, unit ? "%p" : ""), create("small", { text: pair(from, to, unit) }));

function evidence(item, period, events) {
  const records = [...item.byIssuer].sort(([a], [b]) => compareName(a,b))
    .flatMap(([, rows]) => [...rows].sort((a,b) => compareName(a.fund.name,b.fund.name)));
  const daily = (events?.[item.code] || []).filter(e => e.date > period.from && e.date <= period.to);
  const rows = records.map(({fund, change}) => {
    const observations = daily.filter(e => e.ticker === fund.ticker).sort((a,b) => b.date.localeCompare(a.date));
    const dates = change.first === change.last ? change.first : change.first + " ~ " + change.last;
    const summary = "증가 " + change.increases + "회 · 감소 " + change.decreases + "회";
    const detail = observations.length ? create("details", {},
      create("summary", { text: summary }),
      table(["비교 거래일", "CU당 수량 변화", "비중 변화"], observations.map(e => [
        e.from + " → " + e.date, observedCell(e.fromQuantity,e.toQuantity,e.quantityChange,""),
        observedCell(e.fromWeight,e.toWeight,e.deltaPp,"%"),
      ]), { numeric: [1,2], label: fund.name + " 거래일별 변화" })) : create("span", { text: summary });
    return [
      create("span", {}, create("strong", { text: fund.name }), create("small", { text: fund.issuer + " · " + fund.ticker })),
      observedCell(change.fromQuantity,change.toQuantity,change.netQuantity,""),
      observedCell(change.fromWeight,change.toWeight,change.deltaPp,"%"),
      create("div", {}, detail, create("small", { text: dates })),
    ];
  });
  return create("div", { className: "overlap-evidence" },
    create("h4", { text: (item.name || item.code) + " · ETF별 변화" }),
    create("p", { className: "meta", text: "기간 양 끝의 공시를 비교합니다 (" + period.from + " → " + period.to + "). 증가·감소 횟수를 펼치면 거래일별 비중과 수량을 볼 수 있습니다." }),
    table(["ETF · 운용사", "CU당 수량 증감", "비중 증감 (%p)", "수량 변동일"], rows, { numeric:[1,2], label: "ETF별 " + (item.name || item.code) + " 변화" }));
}

export function weightRange(rows) {
  const weights = rows.map(row => row.change.deltaPp).filter(valid);
  if (!weights.length) return "기간 비중 미확보";
  const low = Math.min(...weights), high = Math.max(...weights);
  const first = etfPercent(low, "%p", true), last = etfPercent(high, "%p", true);
  const range = first === last ? first : first + " ~ " + last;
  return range + (rows.length > 1 ? " · " + weights.length + "/" + rows.length + "개 ETF" : "");
}

let periodPreference = "day", weekPreference = false;
export function overlapPanel(data) {
  let key = periodPreference, page = 0, selected = [], search = "";
  const alsoWeek = create("input", { type: "checkbox", checked: weekPreference });
  const weekFilter = create("label", { className: "overlap-week-filter", hidden: true }, alsoWeek, "최근 1주에도 겹친 종목만");
  alsoWeek.onchange = () => { weekPreference = alsoWeek.checked; page = 0; draw(); };
  const count = create("p", { className: "overlap-count", role: "status" });
  const windowText = create("p", { className: "meta" });
  const buttons = Object.entries(periods).map(([value, name]) => {
    const button = create("button", { type: "button", text: name, "aria-pressed": String(value === key) });
    button.onclick = () => {
      periodPreference = key = value; page = 0;
      buttons.forEach((b,i) => b.setAttribute("aria-pressed", String(Object.keys(periods)[i] === key)));
      draw();
    };
    return button;
  });
  const content = create("div");
  const pager = create("div", { className: "etf-pager" });
  const coverageList = create("div");
  const coverageTitle = create("summary");
  const coverageDetails = create("details", { className: "overlap-coverage" }, coverageTitle, coverageList);
  const card = create("article", { className: "card span-12 etf-overlap" },
    create("div", { className: "card-head overlap-head" }, create("div", {}, create("h3", { text: "액티브 운용사 공통 조정 종목" }), windowText),
      create("div", { className: "segmented", role: "group", "aria-label": "공통 조정 비교 기간" }, buttons)),
    create("p", { className: "overlap-guide" }, "두 곳 이상이 같은 종목의 1설정단위(CU)당 수량을 바꿨을 때 표시합니다. 조정일은 서로 다를 수 있습니다. 한 운용사에서 증가와 감소가 모두 관측되면 ‘양방향’입니다. 운용사명 아래는 ETF별 기간 비중 변화(%p)이며, 여러 ETF는 최솟값~최댓값입니다. 비중에는 주가 변동도 반영됩니다."),
    weekFilter, count, content, pager, coverageDetails);
  function draw() {
    const period = data?.periods?.[key];
    const matches = Object.fromEntries(Object.keys(periods).map(k => [k, selectedOverlap(data?.periods?.[k], selected, search)]));
    const overlapPeriods = Object.fromEntries(Object.keys(periods).map(k => [k,new Set(matches[k].items.map(item => item.code))]));
    const { funds, coverage } = matches[key];
    weekFilter.hidden = key !== "month";
    const items = key === "month" && alsoWeek.checked ? matches.month.items.filter(item => overlapPeriods.week.has(item.code)) : matches[key].items;
    const pairs = period?.expectedPairs || 0;
    const observed = coverage.filter(c => c.observedPairs > 0);
    const managers = new Set(observed.map(c => funds.get(c.ticker).issuer));
    const numPairs = observed.reduce((n, c) => n + c.observedPairs, 0);
    const basis = data?.sessionBasis === "issuer_disclosures" ? "운용사 당일 구성종목 공시 기준 · 종가 발표 전 반영 가능" : "ECOS 거래일과 운용사 구성종목 공시 기준";
    windowText.textContent = period?.from && period.to ? period.from + " → " + period.to +
      " · " + basis + ". 1주일은 최근 7일, 1달은 최근 1개월입니다." : "해당 기간 공시 대기";
    count.textContent = "공통 종목 " + items.length + "개 · 관측 운용사 " + managers.size + "곳 · 비교 가능한 ETF " + observed.length + "개 / 선택 " + funds.size + "개" +
      (period && numPairs < funds.size * pairs ? " · 일부 거래일 공시 미확보" : "");
    coverageDetails.hidden = !period || !funds.size;
    coverageTitle.textContent = "비교된 공시 구간 " + numPairs + " / " + (funds.size * pairs) + "개 · ETF별 확인";
    const available = new Map(coverage.map(c => [c.ticker,c]));
    coverageList.replaceChildren(create("p", { className: "meta", text: "공시 구간 하나는 ETF 한 개의 연속 두 거래일입니다. 공시가 빠진 구간, 현금·설정현금, 일부 지수선물처럼 종목 코드를 대조할 수 없는 항목은 집계에서 제외합니다." }),
      table(["선택 ETF", "운용사", "관측 구간", "기간 양 끝 공시", "수량 미공표 행"], [...funds.values()].map(f => {
        const c = available.get(f.ticker);
        return [f.name, f.issuer, (c?.observedPairs || 0) + " / " + pairs, c?.hasEndpoints ? "확보" : "미확보",
          c?.observedPairs && valid(c.missingQuantityRows) ? String(c.missingQuantityRows) : "—"];
      }), { label: "ETF별 공시 관측 범위" }));
    const size = 12, pages = Math.max(1, Math.ceil(items.length / size));
    page = Math.min(page, pages - 1);
    pager.hidden = pages === 1;
    pager.replaceChildren(create("span", { text: (page + 1) + " / " + pages + "페이지" }),
      ...[[-1,"이전"],[1,"다음"]].map(([step,name]) => {
        const b = create("button", { type: "button", className: "button", text: name,
          "aria-label": "공통 종목 " + name + " 페이지", disabled: page + step < 0 || page + step >= pages });
        b.onclick = () => { page += step; draw(); pager.querySelector("button:not(:disabled)")?.focus(); };
        return b;
      }));
    if (!items.length) {
      const message = !period ? "공통 조정 자료를 불러오지 못했습니다."
        : managers.size < 2 ? "공시 구간을 확보한 액티브 운용사 2곳 이상을 선택하면 공통 종목을 비교할 수 있습니다."
        : "현재 검색 조건과 확인된 공시 구간에서 두 곳 이상이 함께 수량을 조정한 종목을 찾지 못했습니다.";
      content.replaceChildren(empty(message));
      return;
    }
    const body = create("tbody");
    const headers = ["종목 · 참여 운용사", "수량 증가", "수량 감소", "양방향"];
    const grid = create("table", { "aria-label": periods[key] + " 종목별 운용사 수량 방향" },
      create("thead", {}, create("tr", {}, headers.map(header => create("th", { scope: "col", text: header })))), body);
    for (const [i,item] of items.slice(page * size, (page + 1) * size).entries()) {
      const id = "etf-overlap-" + key + "-" + (page * size + i);
      const open = create("button", { type:"button", className:"overlap-open", "aria-expanded":"false", "aria-controls":id, text:item.name || item.code });
      const expansion = create("tr", { id, hidden:true });
      open.onclick = () => {
        if (expansion.hidden && !expansion.childElementCount) expansion.append(create("td", { colspan:4 }, evidence(item,period,data.events)));
        expansion.hidden = !expansion.hidden;
        open.setAttribute("aria-expanded", String(!expansion.hidden));
      };
      const seen = Object.keys(periods).filter(k => overlapPeriods[k].has(item.code)).map(k => periods[k]);
      body.append(create("tr", {}, create("th", { scope:"row" }, open, create("small", { text:item.code + " · " + item.byIssuer.size + "곳" }),
        create("small", { className:"overlap-periods", text:"중복 관측 " + seen.join("·"), title:"각 기간 안에서 여러 운용사가 조정한 경우입니다. 조정일은 서로 다를 수 있고 짧은 기간은 긴 기간에 포함됩니다." })),
        ...["increase","decrease","mixed"].map(type => create("td", {}, item.groups[type].length ? item.groups[type].map(issuer =>
          create("div", { className:"overlap-issuer" }, issuer, create("small", { text:weightRange(item.byIssuer.get(issuer)) }))) : "—"))), expansion);
    }
    content.replaceChildren(create("div", { className:"table-scroll", tabindex:"0", role:"region", "aria-label":"공통 종목 조정 내역" }, grid));
  }
  return { card, update(funds, term) { selected = funds; search = term; page = 0; draw(); } };
}
