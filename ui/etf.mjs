import { badge, cardHeading, create, direction, downloadCsv, empty, quantity, signed, sourceLink, table, timestamp, valid } from "./dom.mjs";
import { renderEtfPerformance } from "./etf-performance.mjs";
import { holdingsTrigger } from "./etf-holdings.mjs";

const KINDS = {
  entry: "신규", increase: "확대", decrease: "축소", exit: "편출",
};
const defaults = () => ({ search: "", fundSearch: "", minimum: 0, excluded: new Set(), kinds: new Set(Object.keys(KINDS)), sector: "", issuer: "", strategy: "", availability: "", quantitiesOnly: false });
const state = defaults();
const PUBLISHED_WEIGHT = "공표 비중";

function checkOption(label, checked, handler) {
  const check = create("input", { type: "checkbox", checked });
  check.addEventListener("change", () => handler(check.checked));
  return create("label", {}, check, label);
}

function normalize(text) {
  return String(text ?? "").normalize("NFKC").trim().toLocaleLowerCase("ko-KR").replace(/\s+/g, "");
}

function usable(fund) {
  return fund.latest?.complete === true && fund.previous?.complete === true
    && fund.comparison?.from === fund.previous.date && fund.comparison?.to === fund.latest.date
    && fund.latest.date > fund.previous.date && Array.isArray(fund.comparison.changes);
}

function weightBasis(fund) {
  return fund.comparison?.weightBasis?.trim() || PUBLISHED_WEIGHT;
}

export function sharedQuantityChanges(funds, search = "") {
  const eligible = funds.filter(fund => fund.strategy === "액티브" && fund.issuer && usable(fund))
    .sort((a, b) => b.comparison.to.localeCompare(a.comparison.to) || b.comparison.from.localeCompare(a.comparison.from));
  const period = eligible[0]?.comparison;
  const cohort = eligible.filter(fund => fund.comparison.to === period.to && fund.comparison.from === period.from);
  const byCode = new Map();
  for (const fund of cohort) {
    for (const change of fund.comparison.changes) {
      if (!valid(change.quantityChange) || change.quantityChange === 0) continue;
      const rawCode = String(change.code || "").trim().toUpperCase();
      const code = /^KR7([0-9]{4}[0-9A-Z][0-9])00[0-9]$/.exec(rawCode)?.[1] || rawCode;
      // Unqualified foreign tickers and missing codes cannot identify a security across issuers.
      if (!/^(?:[0-9]{4}[0-9A-Z][0-9]|[A-Z]{2}[A-Z0-9]{9}[0-9]|\S+ [A-Z]{2} EQUITY)$/.test(code)) continue;
      if (!byCode.has(code)) byCode.set(code, { code, name: change.name || code, issuers: new Map(), names: new Set() });
      const security = byCode.get(code);
      security.names.add(change.name || code);
      const sign = Math.sign(change.quantityChange);
      const prior = security.issuers.get(fund.issuer);
      security.issuers.set(fund.issuer, prior === undefined || prior === sign ? sign : 0);
    }
  }
  const items = [...byCode.values()].filter(item => item.issuers.size >= 2 &&
    [item.code, ...item.names].some(label => normalize(label).includes(normalize(search))))
    .map(item => {
      const groups = { increase: [], decrease: [], mixed: [] };
      for (const [issuer, sign] of item.issuers) groups[sign > 0 ? "increase" : sign < 0 ? "decrease" : "mixed"].push(issuer);
      return { code: item.code, name: item.name, total: item.issuers.size, ...groups };
    }).sort((a, b) => b.total - a.total || a.code.localeCompare(b.code)).slice(0, 3);
  return { from: period?.from, to: period?.to, managers: new Set(cohort.map(fund => fund.issuer)).size, items };
}

function basisLabel(fund) {
  const basis = weightBasis(fund);
  return create("span", { className: "etf-weight-basis" + (basis !== PUBLISHED_WEIGHT ? " recalculated" : ""), text: basis });
}

export function etfCheck(fund, issues = []) {
  const failures = issues.filter(issue => issue.code !== "no_published_basket");
  const hasFile = fund.latest?.complete === true;
  const sameDate = hasFile && failures.some(issue => issue.date && issue.date === fund.latest.date);
  const details = issues.map(issue => {
    if (issue.code === "no_published_basket") return issue.message || "조회 범위 내 새 공시 확인 안 됨";
    const label = issue.date === fund.latest?.date && hasFile ? "공시 재확인 실패" : "공시 조회 실패";
    const error = issue.httpStatus ? "HTTP " + issue.httpStatus : issue.code;
    return [issue.date && "조회 대상 " + issue.date, label, error].filter(Boolean).join(" · ");
  });
  if (!details.length && fund.statusReason) details.push(fund.statusReason);
  if (fund.status === "link_only") return { code: "missing", label: "원문 연결", details };
  let label = hasFile ? "비교 대기" : "자료 없음";
  if (usable(fund)) label = sameDate ? "조회일 자료로 비교 가능" : fund.status === "delayed" ? "보관 자료로 비교 가능" : "비교 가능";
  const comparableCode = fund.status === "delayed" && !sameDate ? "delayed" : "current";
  return { code: usable(fund) ? comparableCode : hasFile ? "partial" : "missing", label,
    failed: failures.length > 0, sameDate, details };
}

function dateStatus(fund, issues) {
  const check = etfCheck(fund, issues);
  return create("span", {}, badge(check.code, check.label),
    ...[...new Set(check.details)].map(text => create("small", { text })));
}

function buildResults(title, side) {
  const rows = create("div");
  const count = create("span", { className: "etf-count", role: "status" });
  const previous = create("button", { className: "button", type: "button", text: "이전", "aria-label": title + " 이전 페이지" });
  const next = create("button", { className: "button", type: "button", text: "다음", "aria-label": title + " 다음 페이지" });
  const pageInfo = create("span", { role: "status" });
  const pager = create("div", { className: "etf-pager" }, pageInfo, previous, next);
  const card = create("article", { className: "card span-6 etf-list " + side },
    create("div", { className: "card-head" }, create("h3", { text: title }), count), rows, pager);
  const results = { card, rows, count, title, previous, next, pageInfo, pager };
  previous.addEventListener("click", () => renderRows(results, results.items, "", results.page - 1));
  next.addEventListener("click", () => renderRows(results, results.items, "", results.page + 1));
  return results;
}

function renderRows(results, rows, emptyMessage, page = 0) {
  const size = 30;
  const start = page * size;
  results.page = page;
  results.items = rows;
  results.pager.hidden = rows.length <= size;
  results.previous.disabled = page === 0;
  results.next.disabled = start + size >= rows.length;
  results.pageInfo.textContent = (start + 1) + "–" + Math.min(rows.length, start + size) + " / " + rows.length + "건";
  results.count.textContent = rows.length.toLocaleString("ko-KR") + "건";
  results.rows.replaceChildren(rows.length ? table(
    ["종목 · 구분", "ETF · 비교 기간", "이전 → 현재", "변화폭"],
    rows.slice(start, start + size).map(({ change, fund }) => [
      create("span", {}, create("strong", { text: change.name || change.code }), create("small", {}, badge(change.kind, KINDS[change.kind]), " ", change.code)),
      create("span", {}, fund.name, create("small", { text: fund.comparison.from + " → " + fund.comparison.to })),
      quantity(change.previousWeight, "%", 4) + " → " + quantity(change.newWeight, "%", 4),
      create("strong", { className: direction(change.deltaPp), text: signed(change.deltaPp, "%p", 4) }),
    ]),
    { numeric: [2, 3], label: results.title },
  ) : empty(emptyMessage));
}

export function renderEtf(data, fetchError, returns, returnsError) {
  const funds = data?.etfs || [];
  if (!funds.length) {
    return create("article", { className: "card span-12" },
      cardHeading("ETF 구성 비교"),
      empty(fetchError || "N/A · ETF 공시 데이터가 아직 없습니다."));
  }
  const issuesById = new Map();
  for (const issue of data.errors || []) {
    if (!issuesById.has(issue.id)) issuesById.set(issue.id, []);
    issuesById.get(issue.id).push(issue);
  }
  const coverage = (fund) => usable(fund) ? "비교 가능" : fund.status === "link_only" ? "원문 연결" : "비교 대기";
  const metrics = (label, value) => create("div", {}, create("dt", { text: label }), create("dd", { text: value }));
  const comparable = funds.filter(usable);
  const overview = create("article", { className: "card span-12 etf-overview" },
    create("div", { className: "card-head" }, create("h3", { text: "ETF 보유종목 변화" }),
      create("span", { className: "meta", text: "수집 " + timestamp(data.generatedAt) + " KST" })),
    create("dl", { className: "etf-metrics" },
      metrics("관찰 ETF", funds.length + "개"), metrics("운용사", new Set(funds.map(fund => fund.issuer).filter(Boolean)).size + "곳"),
      metrics("두 날짜 비교 가능", comparable.length + "개"),
      metrics("최신 비교 기준일", comparable.map(fund => fund.comparison.to).sort().at(-1) || "자료 대기")));
  const failed = funds.map(fund => etfCheck(fund, issuesById.get(fund.id))).filter(check => check.failed);
  if (failed.length) overview.append(create("p", { className: "meta etf-refresh-note",
    text: "이번 공시 조회 실패 " + failed.length + "개 ETF · 이 중 " + failed.filter(check => check.sameDate).length
      + "개는 조회 대상일의 전체 보유내역을 이미 보관하고 있습니다." }));

  const filter = create("article", { className: "card card-pad span-12 etf-controls" });
  function facet(key, title, values) {
    const selector = create("select", {}, create("option", { value: "", text: "전체" }),
      [...new Set(values.filter(Boolean))].sort((a,b) => a.localeCompare(b, "ko")).map(value => create("option", { value, text: value })));
    selector.value = state[key];
    selector.addEventListener("change", () => { state[key] = selector.value; update(); });
    return create("label", { className: "field" }, title, selector);
  }
  function searchField(key, label, placeholder) {
    const input = create("input", { type: "search", value: state[key], placeholder });
    input.addEventListener("input", () => { state[key] = input.value; update(); });
    return create("label", { className: "field" }, label, input);
  }
  const categories = create("div", { className: "etf-categories" },
    searchField("fundSearch", "ETF 검색", "상품명 · 코드 · 브랜드"),
    facet("sector", "산업·테마", funds.map(fund => fund.sector)),
    facet("issuer", "운용사", funds.map(fund => fund.issuer)),
    facet("strategy", "운용 방식", funds.map(fund => fund.strategy)),
    facet("availability", "자료 상태", funds.map(coverage)));
  const threshold = create("input", { type: "number", min: 0, max: 100, step: "any", inputmode: "decimal", value: state.minimum });
  threshold.addEventListener("input", () => {
    if (threshold.validity.valid) { state.minimum = threshold.valueAsNumber || 0; update(); }
  });
  const kinds = create("div", { className: "check-group" });
  function changeChecks() {
    kinds.replaceChildren(...Object.entries(KINDS).map(([key, label]) =>
      checkOption(label, state.kinds.has(key), checked => {
        if (checked) state.kinds.add(key);
        else state.kinds.delete(key);
        update();
      })), checkOption("CU당 수량 변동 확인분만", state.quantitiesOnly, checked => {
        state.quantitiesOnly = checked;
        update();
      }));
  }
  const resultsCount = create("span", { className: "meta", role: "status" });
  const csv = create("button", { className: "button", type: "button", text: "변화 내역 CSV" });
  const reset = create("button", { className: "button", type: "button", text: "전체 초기화" });
  const directoryBody = create("div");
  const directoryTitle = create("summary");
  const directory = create("details", { className: "etf-directory" }, directoryTitle, directoryBody);
  const rowFilters = create("div", { className: "etf-row-filters" },
    searchField("search", "보유종목 검색", "종목명 · 코드"), create("label", { className: "field" }, "최소 변화폭 (%p)", threshold),
    create("fieldset", { className: "field-group" }, create("legend", { text: "표에 표시할 변화" }), kinds));
  filter.append(categories, directory, rowFilters,
    create("div", { className: "etf-actions" }, resultsCount, create("div", { className: "action-row" }, reset, csv)));

  const positive = buildResults("신규 · 비중 확대", "etf-positive");
  const negative = buildResults("비중 축소 · 편출", "etf-negative");
  const sharedPeriod = create("p", { className: "meta" });
  const sharedBody = create("div");
  const shared = create("article", { className: "card span-12 etf-shared" },
    create("div", { className: "card-head" }, create("div", {}, create("h3", { text: "여러 액티브 운용사가 수량을 바꾼 종목" }), sharedPeriod)), sharedBody);
  const allRows = comparable.flatMap(fund => fund.comparison.changes.filter(change => Object.hasOwn(KINDS, change.kind))
    .map(change => ({ fund, change })));
  let filtered = [];
  let visible = [];
  let directoryDirty = true;

  function renderDirectory() {
    if (!directory.open || !directoryDirty) return;
    directoryDirty = false;
    const bulk = (label, checked) => {
      const button = create("button", { type: "button", className: "button", text: label });
      button.addEventListener("click", () => {
        visible.forEach(fund => checked ? state.excluded.delete(fund.id) : state.excluded.add(fund.id));
        update();
      });
      return button;
    };
    directoryBody.replaceChildren(create("div", { className: "action-row" }, bulk("목록 전체 선택", true), bulk("목록 선택 해제", false)),
      visible.length ? table(["선택 · ETF", "운용사 · 산업", "최근 보유내역", "비교 상태", "원문"], visible.map(fund => [
        checkOption(create("span", {}, fund.name, create("small", { text: [fund.ticker, fund.strategy].filter(Boolean).join(" · ") })),
          !state.excluded.has(fund.id), checked => {
            if (checked) state.excluded.delete(fund.id);
            else state.excluded.add(fund.id);
            update(false);
          }),
        create("span", {}, fund.issuer, create("small", { text: fund.sector })),
        create("span", {}, fund.latest?.date || "—", usable(fund) && create("small", { text: "이전 " + fund.previous.date }),
          usable(fund) && basisLabel(fund)),
        dateStatus(fund, issuesById.get(fund.id)),
        sourceLink("공시 보기", fund.sourceUrl),
      ]), { label: "ETF 목록 및 자료 출처", className: "etf-source-table" }) : empty("선택한 조건에 해당하는 ETF가 없습니다."));
  }
  directory.addEventListener("toggle", renderDirectory);

  function update(refreshDirectory = true) {
    const term = normalize(state.fundSearch);
    const stock = normalize(state.search);
    visible = funds.filter(fund => (!state.sector || fund.sector === state.sector)
      && (!state.issuer || fund.issuer === state.issuer) && (!state.strategy || fund.strategy === state.strategy)
      && (!state.availability || coverage(fund) === state.availability)
      && [fund.name, fund.ticker, fund.brand, fund.issuer].some(value => normalize(value).includes(term)));
    const selected = visible.filter(fund => !state.excluded.has(fund.id));
    const selectedIds = new Set(selected.map(fund => fund.id));
    const ready = selected.filter(usable).length;
    const common = sharedQuantityChanges(selected, stock);
    sharedPeriod.textContent = common.to ? common.from + " → " + common.to + " · 선택한 운용사 " + common.managers + "곳 비교 · 1설정단위(CU)당 수량이 바뀐 운용사 수 상위 3종목" : "선택한 액티브 ETF의 공시 기준일을 비교합니다.";
    const groupLabel = names => names.length ? create("span", {}, names.length + "곳", create("small", { text: names.join(" · ") })) : "—";
    sharedBody.replaceChildren(common.items.length ? table(["종목", "수량 증가", "수량 감소", "같은 운용사 내 방향 혼재"],
      common.items.map(item => [create("span", {}, item.name, create("small", { text: item.code })),
        groupLabel(item.increase), groupLabel(item.decrease), groupLabel(item.mixed)]), { label: "수량을 바꾼 운용사 수 상위 3종목" })
      : empty(common.managers < 2 ? "같은 두 날짜의 보유내역을 비교할 수 있는 액티브 운용사가 2곳 이상 필요합니다." : "같은 종목에서 수량 변화를 확인한 운용사가 2곳 이상인 사례가 없습니다."));
    filtered = allRows.filter(({ fund, change }) => selectedIds.has(fund.id) && state.kinds.has(change.kind)
      && (!state.quantitiesOnly || (valid(change.quantityChange) && change.quantityChange !== 0))
      && [change.name, change.code].some(value => normalize(value).includes(stock))
      && (state.minimum === 0 || (valid(change.deltaPp) && Math.abs(change.deltaPp) >= state.minimum)));
    filtered.sort((a, b) => (Math.abs(b.change.deltaPp ?? 0) - Math.abs(a.change.deltaPp ?? 0))
      || String(a.change.name || a.change.code).localeCompare(String(b.change.name || b.change.code), "ko"));
    directoryTitle.textContent = "ETF 선택 및 공시 원문 · " + selected.length + " / " + visible.length + "개 선택";
    resultsCount.textContent = "선택한 ETF 중 비교 가능 " + ready + "개 · 조건에 맞는 변화 " + filtered.length.toLocaleString("ko-KR") + "건";
    const message = !visible.length ? "조건에 해당하는 ETF가 없습니다." : !selected.length ? "목록에서 ETF를 선택하세요."
      : !ready ? "선택한 ETF는 두 날짜의 전체 보유내역이 확보되면 비교할 수 있습니다." : "조건에 맞는 변화가 없습니다.";
    renderRows(positive, filtered.filter(({ change }) => change.kind === "entry" || change.kind === "increase"), message);
    renderRows(negative, filtered.filter(({ change }) => change.kind === "exit" || change.kind === "decrease"), message);
    csv.disabled = !filtered.length;
    if (refreshDirectory) directoryDirty = true;
    renderDirectory();
  }

  reset.addEventListener("click", () => {
    Object.assign(state, defaults());
    categories.querySelectorAll("select,input").forEach(control => { control.value = ""; });
    rowFilters.querySelector('input[type="search"]').value = "";
    threshold.value = "0";
    changeChecks();
    update();
  });
  csv.addEventListener("click", () => downloadCsv("etf-holdings-changes.csv", [
    ["종목코드", "종목명", "ETF", "ETF 코드", "분류", "이전 기준일", "현재 기준일", "비중 기준", "이전 비중 (%)", "현재 비중 (%)", "변화 (%p)", "CU당 수량 변화"],
    ...filtered.map(({ fund, change }) => [change.code, change.name, fund.name, fund.ticker, KINDS[change.kind],
      fund.comparison.from, fund.comparison.to, weightBasis(fund), change.previousWeight, change.newWeight, change.deltaPp, change.quantityChange]),
  ]));
  const criteria = create("details", { className: "card etf-criteria span-12" },
    create("summary", { text: "비중 변화와 실제 매매를 어떻게 구분하나요?" }),
    create("p", { className: "notice", text: "신규·편출은 두 전체 보유 목록에 종목이 나타나거나 사라진 경우입니다. 보유 수량이 같아도 가격 차이로 비중이 달라집니다. 수량 필터는 1설정단위(CU)당 수량 변화가 확인된 건을 보여줍니다. 수량 변화에도 기업행동 등이 반영될 수 있습니다." }),
    comparable.some(fund => weightBasis(fund) !== PUBLISHED_WEIGHT) && create("p", { className: "notice", text: "재계산 비중은 현금을 포함한 전체 평가액 대비 종목 평가액입니다. ETF 목록에서 각 상품의 비중 기준을 확인할 수 있습니다." }));
  changeChecks();
  update();
  return [renderEtfPerformance(funds, returns, holdingsTrigger, returnsError), overview, filter, positive.card, negative.card, shared, criteria];
}
