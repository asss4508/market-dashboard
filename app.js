import { badge, byId, create, direction, empty, format, koreaDate, quantity, signed, sourceLink, sparkline, timestamp, toDay, valid } from "./ui/dom.mjs";
import { chartCard, clearSharedDate, destroyPlots } from "./ui/charts.mjs";
import { renderEtf } from "./ui/etf.mjs";
import { marketAveragePanel } from "./ui/breadth-ma.mjs";
import { renderUsDerivatives, usBounds } from "./ui/us-derivatives.mjs";
import { renderPersonalKrx, refreshPersonalKrx } from "./ui/krx-personal.mjs";
import { seriesFreshness } from "./ui/freshness.mjs";
import { renderAvailability } from "./ui/availability.mjs";
import { personalFlows } from "./ui/personal-flows.mjs";
import { CREDIT, FLOWS, FX, HEADLINES, PAGES, SCORE_LABELS, comparisonLabel, fetchData, flowLine, loadOriginalData, selectFlow, selectIndex, withPersonalHistory } from "./ui/market.mjs";
import { buildBriefing, dashboardBefore, etfHighlights, renderBriefing } from "./ui/briefing.mjs";
import { yearOverYear } from "./ui/money.mjs";
import { averagePoints, historyPoints, rollingMean, spliceRebuilt } from "./ui/breadth-history.mjs";
import { renderBacktest, renderConclusion, renderContributors, renderCorrelations, renderMetrics, renderScores, renderSeriesTable, renderStatus } from "./ui/research-view.mjs";

const presets = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60, "10Y": 120, ALL: null };
const emptyDashboard = { schemaVersion: 1, generatedAt: null, series: {}, catalog: [], diagnostics: [] };
const state = {
  page: "overview", preset: "1Y", range: null, bounds: null, indexed: false,
  dashboard: emptyDashboard, etf: null, etfReturns: null, etfOverlap: null, intraday: null, research: null, analytics: null,
  previousResearch: null, breadthHistory: null, breadthAverages: null, config: null, errors: [], etfError: null, etfReturnsError: null, busy: true, flowWindow: 20,
};
const liquidityBalances = [
  { key: "liquidity-cma", title: "CMA 계좌잔고", ids: ["cma"], subtitle: "일별 · 개인과 기관의 CMA 잔고 합계 · 조원" },
  { key: "liquidity-mmf", title: "MMF 순자산총액", ids: ["mmf"], subtitle: "일별 · 공모·사모 단기금융펀드 · 조원" },
  { key: "liquidity-m2", title: "광의통화 M2", ids: ["kr_m2"], subtitle: "월별 · 한국은행 원계열 평잔 · 조원" },
];
const allChartSpecs = [
  { key: "kospi", title: "코스피", ids: ["kospi"], technical: true },
  { key: "kosdaq", title: "코스닥", ids: ["kosdaq"], technical: true },
  { key: "margin", title: "신용거래융자 잔고", ids: CREDIT },
  { key: "deposit", title: "투자자예탁금 추이", ids: ["deposit"] },
  { key: "reverse", title: "일별 반대매매 금액", ids: ["forced_sales"] },
  { key: "flow", title: "투자자별 매매동향", ids: FLOWS, cumulative: true, subtitle: "코스피+코스닥 합산 · 조회 구간 누적 순매수" },
  { key: "us10y", title: "미국 10년물 국채금리", ids: ["us10y"] },
  { key: "fx", title: "원화 환율", ids: FX, exclusive: true },
  ...liquidityBalances,
];

const personal = personalFlows(() => {
  if (state.busy) return;
  const previous = state.bounds;
  state.bounds = fullBounds();
  if (previous && state.preset && (previous.from !== state.bounds.from || previous.to !== state.bounds.to)) {
    selectRange(state.preset);
  } else if (["flows", "charts"].includes(state.page)) renderView();
});
function flowSource(id) {
  const publicId = selectFlow(state.dashboard, id);
  const local = personal.series?.[id + "_personal"];
  const published = state.dashboard.series[publicId];
  return withPersonalHistory(published, local);
}

function readPreference(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function setPreference(key, value) {
  try { localStorage.setItem(key, value); } catch { /* Preferences remain available in this tab. */ }
}

const systemTheme = matchMedia("(prefers-color-scheme: dark)");
let theme = readPreference("kr-market-theme");

function renderTheme() {
  const dark = theme === "dark" || theme !== "light" && systemTheme.matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  byId("theme-icon").textContent = dark ? "☀" : "☾";
  byId("theme-label").textContent = dark ? "라이트 모드" : "다크 모드";
  byId("theme-toggle").setAttribute("aria-label", dark ? "라이트 모드로 전환" : "다크 모드로 전환");
}

function findSeries(id) {
  const { dashboard, research } = state;
  let selected = id;
  if (id === "kospi") selected = research?.benchmark?.id || selectIndex(dashboard, id);
  if (id === "kosdaq") selected = selectIndex(dashboard, id);
  if (FLOWS.includes(id)) return flowSource(id);
  return dashboard.series[selected] || dashboard.series[id];
}

function whyMissing(id) {
  const series = findSeries(id);
  const entry = state.dashboard.catalog.find((item) => item.id === (series?.id || id));
  return series?.error || entry?.limitation || "검증된 관측치를 확보하지 못했습니다.";
}

// 자료가 없는 헤드라인(예: VKOSPI)은 대체 지표로 자리를 채운다.
function headlineEntries() {
  return HEADLINES.map(([id, label, , fallback, fallbackLabel]) =>
    fallback && !findSeries(id)?.points?.length ? [fallback, fallbackLabel] : [id, label]);
}

function appendHeadline(id, label) {
  const series = findSeries(id);
  const current = series?.points?.at(-1);
  const previous = series?.points?.at(-2);
  const tile = create("article", { className: "market-tile", "data-series": id, "aria-label": label });
  const dataStatus = seriesFreshness(series);
  tile.append(create("div", { className: "tile-top" }, create("h2", { className: "tile-name", text: label }),
    dataStatus.code !== "current" ? badge(dataStatus.badgeCode, dataStatus.label) : sparkline(series?.points?.slice(-60))));
  const value = current ? quantity(current.value) : "N/A";
  tile.append(create("p", { className: "tile-value" }, value, current?.value != null && series.unit && create("small", { text: " " + series.unit })));
  if (current && previous) {
    const amount = current.value - previous.value;
    const change = series.unit === "%" ? signed(amount, "%p", 3)
      : previous.value ? signed(amount / previous.value * 100, "%") : signed(amount, series.unit);
    const mark = amount > 0 ? "▲ " : amount < 0 ? "▼ " : "";
    const comparison = comparisonLabel(current.date, previous.date, series.frequency);
    tile.append(create("p", { className: "tile-move " + direction(amount), title: "비교 기준일 " + previous.date + " → " + current.date,
      text: (change === "0%" || amount === 0 ? "보합" : mark + change) + " · " + comparison }));
  } else {
    tile.append(create("p", { className: "tile-missing", text: current ? "비교 관측치 없음" : whyMissing(id), title: whyMissing(id) }));
  }
  tile.append(create("div", { className: "tile-meta" },
    create("span", { text: current?.date ? current.date + " 기준" : "관측일 N/A" }),
    series?.source && sourceLink(series.source.name, series.source.url)));
  return tile;
}

function actualLine(id, index, spec) {
  const line = findSeries(id);
  const points = spec.points?.[id] || line?.points || [];
  const isFx = spec.exclusive;
  const labels = { eurkrw: "원/유로", jpykrw100: "원/엔(100엔)", cnykrw: "원/위안" };
  return {
    ...line, id, points, color: spec.colors?.[index] || index + 1,
    label: spec.labels?.[id] || (isFx && labels[id]) || line?.label || id,
    cumulative: spec.cumulative,
    hidden: isFx && index > 0,
  };
}

function normalizeChartSpec(spec) {
  const sources = spec.ids || [];
  const data = spec.lines || sources.map((id, index) => actualLine(id, index, spec));
  if (spec.exclusive && data.filter((line) => line.points.length).every((line) => line.hidden)) {
    const first = data.find((line) => line.points.length);
    if (first) first.hidden = false;
  }
  const reasons = [...new Set(sources.filter((id) => !findSeries(id)?.points?.length).map(whyMissing))];
  const limitations = data.flatMap((line) => {
    if (line.error) return [line.label + " · " + line.error];
    if (line.status === "delayed" && line.asOf) return [line.label + " · " + line.asOf + " 이후 새 관측 미확보"];
    if (!line.points.length && sources.includes(line.id)) return [line.label + " N/A"];
    return [];
  });
  return {
    ...spec, lines: data,
    missing: spec.missing || (reasons.length ? "N/A · " + reasons.join(" ") : null),
    footnote: [spec.footnote, ...limitations].filter(Boolean).join(" · "),
  };
}

function chart(spec) {
  const view = { range: state.range, bounds: state.bounds, indexed: state.indexed };
  return chartCard(normalizeChartSpec(spec), {
    view, technical: state.analytics, dialog: openDialog, onZoom: applyCustomRange,
  });
}

function spec(key, title, ids, options = {}) {
  return { key, title, ids, ...options };
}

function featureCharts(key, title, ids, options = {}) {
  const chartLines = (state.research?.features || []).filter((item) => ids.includes(item.id)).map((item, index) => ({
    id: item.id, label: item.label, points: item.history || [], unit: item.unit, color: index + 1,
  }));
  return chart({ key, title, lines: chartLines, ...options });
}

function overview() {
  const featureIds = ["rsi", "disparity60", "rv20", "trend200", "momentum20", "creditDeposit", "foreign20", "institution20"];
  return [
    briefingCard(),
    renderConclusion(state.research, { freshness: freshnessNotice() }),
    chart(spec("overview-kospi", "코스피 종가", ["kospi"], { hero: true, span: "span-8", technical: true })),
    renderScores(state.research),
    chart(spec("overview-fx", "주요 원화 환율", FX, { exclusive: true, span: "span-12" })),
    renderContributors(state.research),
    renderMetrics("시장 핵심 통계", state.research?.features || [], featureIds),
  ];
}

function briefingCard() {
  scheduleBriefingInputs();
  const briefing = buildBriefing(findSeries, state.research, state.previousResearch, koreaDate());
  const etf = state.etfIntelligence ? etfHighlights(state.etfIntelligence) : null;
  return renderBriefing(briefing, { etf, etfAsOf: state.etfIntelligence?.asOf, etfError: !etf && etfBrief === "failed" });
}

function refreshBriefing() {
  const node = byId("briefing");
  if (node && state.page === "overview" && !state.busy) node.replaceWith(briefingCard());
}

// 브리핑의 보조 자료(전일 점수, ETF 신호)는 첫 화면을 그린 뒤 따로 불러온다.
// 분석 결과마다 전일 점수를 한 번만 계산하고, ETF 공시는 실패하면 자동으로 다시 받지 않는다.
let previousAttempt = null, etfBrief = "idle";
function scheduleBriefingInputs() {
  const research = state.research;
  if (!state.previousResearch && research?.benchmark?.id && previousAttempt !== research && state.analytics && state.config) {
    previousAttempt = research;
    // 첫 화면을 그린 뒤 브라우저가 한가할 때 계산한다.
    const idle = globalThis.requestIdleCallback || ((task) => setTimeout(task, 50));
    idle(() => {
      if (state.research !== research) return;
      try {
        const date = state.dashboard.series[research.benchmark.id]?.asOf;
        if (date) state.previousResearch = state.analytics.buildResearch(dashboardBefore(state.dashboard, date), state.config);
      } catch { /* 전일 점수 없이 표시한다. */ }
      if (state.previousResearch) refreshBriefing();
    }, { timeout: 2000 });
  }
  if (!state.etfIntelligence && etfBrief === "idle") {
    etfBrief = "loading";
    fetchData("data/etf-intelligence.json", data => Array.isArray(data?.signals) && !!data.stocks).then(({ value }) => {
      etfBrief = value ? "idle" : "failed";
      if (value && !state.etfIntelligence) state.etfIntelligence = value;
      refreshBriefing();
    });
  }
}

function flows() {
  const width = state.flowWindow;
  const periods = create("div", { className: "segmented", role: "group", "aria-label": "누적 기간" });
  for (const days of [5, 20, 60]) {
    const option = create("button", { type: "button", text: days + "일", "aria-pressed": String(width === days) });
    option.addEventListener("click", () => {
      state.flowWindow = days;
      renderView();
      byId("flow-window").querySelector('[aria-pressed="true"]')?.focus();
    });
    periods.append(option);
  }
  const panel = create("article", { className: "card card-pad span-12 action-row", id: "flow-window" },
    create("h3", { text: "이동 누적 기간" }), periods);
  const points = Object.fromEntries(FLOWS.map((id) => [id, flowLine(findSeries(id), width)]));
  const turnoverIds = ["kospi_turnover", "kosdaq_turnover"];
  const volumes = ["kospi_volume", "kosdaq_volume"];
  const capIds = ["kospi_marketcap", "kosdaq_marketcap", "kosdaq_marketcap_monthly"];
  const foreignEcos = ["foreign_net_ecos", "foreign_net_kospi", "foreign_net_kosdaq"].filter((id) => findSeries(id));
  const selectedFlows = FLOWS.map(flowSource);
  const flowData = { ...state.dashboard, series: { ...state.dashboard.series,
    ...Object.fromEntries(selectedFlows.filter(Boolean).map(line => [line.id, line])) } };
  const monthlyFlows = ["institution_net_monthly", "individual_net_monthly", "foreign_net_monthly"];
  return [
    personal.panel(),
    renderAvailability("투자자별 관측일과 출처", selectedFlows.map((line, i) => line?.id || FLOWS[i]), flowData, {
      message: personal.series ? "기관·개인 차트에는 기존 공개 이력과 이 기기의 수급을 함께 표시합니다. 날짜가 겹치면 공개값을 사용합니다. 시장 점수와 백테스트는 공개 자료 기준입니다."
        : "기관·개인의 일별 공개 이력은 보관 자료입니다. 외국인 수급과 비교할 때 관측일을 확인하세요.",
    }),
    chart(spec("flow-daily", "일별 순매수", FLOWS, { allowIndexed: false, subtitle: "코스피+코스닥 합산" })),
    chart(spec("flow-cumulative", "조회 구간 누적 순매수", FLOWS, { cumulative: true, subtitle: "코스피+코스닥 합산" })),
    panel,
    chart(spec("flow-rolling", width + "거래일 이동 누적 순매수", FLOWS, { points, allowIndexed: false, subtitle: "코스피+코스닥 합산" })),
    chart(spec("flow-turnover", "시장별 거래대금", turnoverIds)),
    volumes.some(id => findSeries(id)?.points?.length) && chart(spec("flow-volume", "시장별 거래량", volumes, {
      subtitle: "거래된 주식 수 · 단위 만주", allowIndexed: false,
    })),
    foreignEcos.length ? chart(spec("flow-ecos", "외국인 순매수 · ECOS", foreignEcos, { allowIndexed: false, span: "span-12" })) : null,
    chart(spec("flow-monthly", "투자자별 월별 순매수 · ECOS", monthlyFlows, { allowIndexed: false, span: "span-12",
      subtitle: "월별 거래대금 · 일별 차트와 별도 공표 범위",
      footnote: "관측일은 보고월 말일입니다. ECOS 공표 범위의 월간 합계이며, 일별 수급이나 코스피·코스닥 합산 수급으로 이어 붙이지 않습니다." })),
    renderSeriesTable("수급·거래 자료", [...foreignEcos, ...monthlyFlows, ...turnoverIds, ...volumes, ...capIds], state.dashboard),
    renderMetrics("수급 분포", state.research?.features || [],
      ["foreign20", "institution20", "individual20", "foreign20Turnover", "institution20Turnover"]),
  ];
}

// 월별 잔액·지수는 늘 오르는 수준보다 전년 같은 달 대비 증가율(%)로 추세를 본다.
function growthChart(key, title, entries, options = {}) {
  const lines = entries.map(([id, label], index) => {
    const line = findSeries(id);
    return { id: id + "_yoy", label, unit: "%", frequency: "monthly", color: index + 1,
      points: yearOverYear(line?.points), source: line?.source };
  });
  return chart({ key, title, lines, allowIndexed: false, ...options });
}

function liquidity() {
  const m2 = liquidityBalances.find((item) => item.key === "liquidity-m2");
  return [
    chart(spec("liquidity-deposit", "투자자예탁금", ["deposit"])),
    chart(spec("liquidity-margin", "신용거래융자 잔고", CREDIT)),
    growthChart("liquidity-m2-growth", "M2 증가율", [["kr_m2", "M2 증가율"]], {
      subtitle: "월별 · 전년동월비 · 한국은행 원계열 평잔",
      footnote: "같은 달의 전년 잔액과 비교합니다. 공표 시차로 최근 1~2개월은 아직 없을 수 있습니다.",
    }),
    chart(m2),
    chart(spec("liquidity-forced", "일별 반대매매 금액", ["forced_sales"])),
    featureCharts("liquidity-leverage", "신용융자 / 투자자예탁금", ["creditDeposit"]),
    ...liquidityBalances.filter((item) => item !== m2).map(chart),
    chart(spec("liquidity-kofr", "KOFR · 익일물 RP 금리", ["kr_rp"], {
      allowIndexed: false, span: "span-12", subtitle: "국채·통안증권 담보 원화 익일물 RP 실거래 기반 · 연율",
    })),
    renderSeriesTable("유동성 자료", ["deposit", ...CREDIT, "forced_sales", "cma", "mmf", "kr_m2", "kr_rp"], state.dashboard),
    renderMetrics("유동성 분포", state.research?.features || [], ["creditGrowth20", "creditDeposit", "forcedSales5"]),
  ];
}

const REBUILT_FIELDS = { breadth_up: "up", breadth_down: "down", breadth_flat: "flat", breadth_up_pct: "upPct",
  breadth_high52: "high52", breadth_low52: "low52" };
const rebuiltSource = { name: "재계산 · 현재 상장 종목 기준", url: "https://aikstockdata.com/datasets" };

// 공표 집계가 시작되기 전 구간은 종목별 종가 재계산 값으로 잇는다(화면 표시용, 점수·백테스트 제외).
let breadthHistoryLoading = false;
async function loadBreadthHistory() {
  if (state.breadthHistory !== null || breadthHistoryLoading) return;
  breadthHistoryLoading = true;
  const [history, averages] = await Promise.all([
    fetchData("data/breadth-history.json", data => data?.schemaVersion === 1 && Array.isArray(data.columns) && Array.isArray(data.rows)),
    fetchData(publicFile("breadth-averages", publication?.market), data => data?.schemaVersion === 1 && Array.isArray(data.rows)),
  ]);
  breadthHistoryLoading = false;
  state.breadthHistory = history.value || false;
  state.breadthAverages = averages.value;
  if (state.page === "breadth" && !state.busy) refreshCurrentView();
}

function breadthLines(ids) {
  return ids.map((id, index) => {
    const published = findSeries(id);
    const line = spliceRebuilt(published, historyPoints(state.breadthHistory, REBUILT_FIELDS[id]), { rebuilt: rebuiltSource });
    return { ...line, id, label: published?.label || id, color: index + 1 };
  });
}

function rebuiltFootnote(lines) {
  const until = lines.map(line => line.rebuiltUntil).filter(Boolean).sort().at(-1);
  return until ? until + "까지는 종목별 종가 재계산(현재 상장 종목 기준), 이후는 공표 값입니다. 날짜별 출처는 차트에서 확인할 수 있습니다." : null;
}

function breadthChart(key, title, ids, options = {}) {
  if (!state.breadthHistory) return chart(spec(key, title, ids, options));
  const lines = breadthLines(ids);
  const footnote = [options.footnote, rebuiltFootnote(lines)].filter(Boolean).join(" · ");
  // 촘촘한 일별 비율 위에 거래일 평균선을 겹쳐 장기 추세를 읽게 한다.
  if (options.smooth) {
    lines[0] = { ...lines[0], muted: true };
    lines.push({ id: ids[0] + "_mean" + options.smooth, label: options.smooth + "거래일 평균", unit: lines[0].unit, emphasis: true,
      frequency: lines[0].frequency, color: 2, points: rollingMean(lines[0].points, options.smooth),
      source: { name: "위 일별 값의 " + options.smooth + "거래일 단순 평균" } });
  }
  return chart({ key, title, lines, ...options, footnote });
}

function averageLines() {
  const computed = { name: "공개 일별 종가로 계산 · 한국주식데이터", url: "https://aikstockdata.com/downloads" };
  return [20, 60, 120, 200].map((window, index) => {
    const own = { id: "above_ma" + window + "_long", label: window + "일선 상회", unit: "%", frequency: "daily",
      points: averagePoints(state.breadthAverages, window), source: computed };
    return { ...spliceRebuilt(own, historyPoints(state.breadthHistory, "ma" + window), { rebuilt: rebuiltSource }), color: index + 1 };
  });
}

function rebuiltNotice(publishedFrom) {
  const history = state.breadthHistory;
  const at = history.columns.indexOf("total");
  const first = history.rows[0], last = history.rows.at(-1);
  const checks = history.validation || {};
  const gap = (key, unit) => checks[key] ? format(checks[key].meanAbsGap, 2) + unit : "N/A";
  const wide = create("button", { type: "button", className: "button", text: "5년 추이 보기", "data-action": "breadth-five-years" });
  wide.addEventListener("click", () => {
    selectRange("5Y");
    // 다시 그린 뒤에도 키보드 위치를 같은 버튼에 둔다.
    byId("view").querySelector("[data-action=breadth-five-years]")?.focus({ preventScroll: true });
  });
  return create("article", { className: "card card-pad span-12" },
    create("div", { className: "card-head" },
      create("div", {}, create("h3", { text: "장기 추이 · 재계산 포함" }),
        create("p", { className: "meta", text: first[0] + " ~ " + last[0] + " · " + format(history.rows.length, 0) + "거래일" })),
      create("div", { className: "action-row" }, wide)),
    create("p", { text: (publishedFrom ? publishedFrom + " 이전" : "공표 집계가 없는") + " 구간은 한국주식데이터의 종목별 일별 종가로 다시 계산한 값입니다. "
      + "현재 상장 종목 기준이라 과거로 갈수록 상장폐지·합병된 종목이 빠집니다(집계 종목 " + format(first[at], 0) + "개 → " + format(last[at], 0) + "개). "
      + "그만큼 과거의 하락 종목과 52주 신저가는 적게, 상승 비율은 높게 잡힐 수 있습니다." }),
    create("p", { className: "meta", text: "공표 집계와 겹치는 " + (checks.up?.sessions || 0) + "거래일의 평균 차이 · 상승 비율 " + gap("upPct", "%p")
      + " · 상승 종목 " + gap("up", "개") + " · 52주 신고가 " + gap("high52", "개") + " · 52주 신저가 " + gap("low52", "개")
      + ". 52주 기록은 공표 집계와 맞춰 국내 보통주(우선주·스팩·리츠·외국 기업 제외)로 셉니다. 화면 표시용이며 시장 점수와 백테스트에는 쓰지 않습니다." }));
}

function breadth() {
  const counts = ["breadth_up", "breadth_down", "breadth_flat"];
  const extremes = ["breadth_high52", "breadth_low52"];
  const average = ["above_ma20", "above_ma60", "above_ma120", "above_ma200"];
  const indices = ["equal_weight", "large_cap", "small_cap"];
  const observed = [...counts, "breadth_total", "breadth_up_pct", ...extremes];
  const scope = "코스피·코스닥·코넥스 수록 종목 · 종가 기준";
  const kosdaqDates = new Set((findSeries("kosdaq_ecos")?.points || []).map(p => p.date));
  const sessions = (findSeries("kospi_ecos")?.points || []).map(p => p.date).filter(day => kosdaqDates.has(day));
  const source = "한국주식데이터 집계 · 원천 금융위원회 공공데이터포털";
  const available = ids => ids.filter(id => findSeries(id)?.points?.length);
  const rebuilt = Boolean(state.breadthHistory);
  const pending = [...(rebuilt ? [] : average), ...indices].filter(id => !available([id]).length);
  return [
    rebuilt && rebuiltNotice(findSeries("breadth_total")?.points?.[0]?.date),
    breadthChart("breadth-advance", "상승·하락·보합 종목 수", counts, { subtitle: scope, span: "span-12", allowIndexed: false, footnote: source }),
    breadthChart("breadth-share", "상승 종목 비율", ["breadth_up_pct"], { subtitle: "보합을 포함한 집계 종목 중 상승한 비율", allowIndexed: false, smooth: 20 }),
    breadthChart("breadth-high-low", "52주 신고가·신저가", extremes, { subtitle: "종가 기준 · 당일 체결 및 200거래일 이상 이력 보유 종목", allowIndexed: false }),
    rebuilt && chart({ key: "breadth-ma-long", title: "이동평균 상회 비율", lines: averageLines(), span: "span-12", allowIndexed: false,
      subtitle: "코스피·코스닥 · 당일 종가가 각 기간 이동평균보다 높은 종목 비율",
      footnote: "재계산 구간 이후는 아래 표와 같은 공개 일별 종가 계산값이며, 계산에 필요한 거래일이 쌓이면 이어집니다." }),
    marketAveragePanel(sessions, publication?.market || state.dashboard.generatedAt),
    available(average).length > 0 && chart(spec("breadth-ma", "이동평균 상회 비율", available(average))),
    available(indices).length > 0 && chart(spec("breadth-index", "동일가중·규모별 지수", available(indices))),
    renderAvailability("시장확산도 관측일과 수집 시각", observed, state.dashboard, {
      message: "관측일은 종가 기준 거래일입니다. 원천은 통상 다음 거래일 저녁에 공개하며, 매시간 새 공표분을 확인합니다.",
    }),
    pending.length > 0 && create("details", { className: "card card-pad span-12" },
      create("summary", { text: "추가 지표의 자료 요건" }),
      ...pending.map(id => create("p", {}, create("strong", { text: findSeries(id)?.label || id }), " · " + whyMissing(id)))),
  ];
}

function valuations() {
  const multiples = ["ttm_per", "forward_per", "pbr"];
  const rates = ["dividend_yield", "eps_revision"];
  const monthlyPer = "kospi_per_monthly";
  const monthlyDividend = "kospi_dividend_monthly";
  const monthlySubtitle = "ECOS 월별 공표 · 관측일은 보고월 말일";
  const medianPer = ["kospi_pe_ttm_median", "kosdaq_pe_ttm_median"];
  const medianPbr = ["kospi_pb_median", "kosdaq_pb_median"];
  const sampleText = ids => ids.map(id => {
    const point = findSeries(id)?.points?.at(-1);
    const basis = point?.valuationBasis;
    return findSeries(id)?.scope + " " + (basis ? basis.sampleCount + "/" + basis.tradedCount + "종목 (" + point.date + ")" : "표본 대기");
  }).join(" · ");
  const estimates = [["kospi_per_price_estimate", "추정 PER", "이익을 고정하고 지수의 등락률을 월간 PER에 곱합니다."],
    ["kospi_dividend_price_estimate", "추정 배당수익률", "배당을 고정하고 지수의 가격 배율로 월간 배당수익률을 나눕니다."]];
  return [
    chart(spec("valuation-daily-pe", "일별 종목 TTM PER 중앙값", medianPer, {
      subtitle: "체결 종목 중 흑자·양의 PER 표본 · " + sampleText(medianPer),
      footnote: "각 종목의 시가총액을 최근 4분기 순이익으로 나눈 뒤 중앙값을 구합니다. 수록된 종목에 동일한 가중치를 둡니다.",
    })),
    chart(spec("valuation-daily-pb", "일별 종목 PBR 중앙값", medianPbr, {
      subtitle: "체결 종목 중 양의 자본·PBR 표본 · " + sampleText(medianPbr),
      footnote: "시가총액과 최근 정기보고서 자본총계로 계산한 종목 배수입니다. 한국주식데이터 · 금융감독원 DART · 금융위원회 공공데이터포털.",
    })),
    renderSeriesTable("일별 종목 배수 · 시장 지수와 별도 집계", [...medianPer, ...medianPbr], state.dashboard),
    ...estimates.map(([id, label, formula]) => {
      const basis = findSeries(id)?.points?.at(-1)?.valuationBasis;
      return chart(spec("valuation-" + id, "코스피 일별 가격반영 " + label, [id], {
        subtitle: basis ? "최근 추정의 기준월 " + basis.month.slice(0,7) + " · 기준 종가 " + quantity(basis.close, "pt") : "기준월 확인 대기",
        footnote: formula + " 기준월 이후 이익·배당·구성 변화를 반영하지 않은 추정치입니다.",
      }));
    }),
    chart(spec("valuation-monthly-per", "월별 코스피 공표 PER", [monthlyPer], {
      subtitle: monthlySubtitle, footnote: "ECOS 공표값을 표시합니다. 세부 PER 산정 기준은 확인이 필요합니다.",
    })),
    chart(spec("valuation-monthly-dividend", "월별 코스피 공표 배당수익률", [monthlyDividend], { subtitle: monthlySubtitle })),
    renderSeriesTable("코스피 월별 공표 밸류에이션", [monthlyPer, monthlyDividend], state.dashboard),
    multiples.some(id => findSeries(id)?.points?.length) && chart(spec("valuation-multiples", "PER · PBR", multiples)),
    rates.some(id => findSeries(id)?.points?.length) && chart(spec("valuation-rates", "배당수익률 · 이익 전망 변화", rates)),
    [...multiples, ...rates].some(id => findSeries(id)?.points?.length) &&
      renderSeriesTable("추가 밸류에이션 지표", [...multiples, ...rates].filter(id => findSeries(id)?.points?.length), state.dashboard),
    create("details", { className: "card card-pad span-12" },
      create("summary", { text: "공식 일별 지수 배수와 이익 전망 자료" }),
      create("p", { text: "공식 일별 지수 PER·PBR, 12개월 선행 PER와 EPS 전망 변화는 공개 제공 가능한 시계열이 확보되면 표시합니다." })),
  ];
}

function derivatives() {
  const price = ["futures_price", "kospi200"];
  const oi = ["futures_oi", "futures_volume", "futures_net_foreign"];
  const options = ["option_call_oi", "option_put_oi", "option_call_volume", "option_put_volume"];
  const program = ["program_arb", "program_nonarb"];
  const monthlyFutures = "index_futures_volume_monthly";
  const monthlyOptions = ["index_option_call_volume_monthly", "index_option_put_volume_monthly"];
  const monthlyPcr = "index_option_volume_pcr_monthly";
  const dailyIds = [...price, ...oi, ...options, "vkospi", ...program];
  const dailyCards = [
    ["derivatives-price", "코스피 200 현물과 선물", price],
    ["derivatives-oi", "선물 거래량·미결제약정·외국인 순매수", oi],
    ["derivatives-oi-options", "콜·풋 미결제약정", options.slice(0, 2)],
    ["derivatives-vol-options", "콜·풋 거래량", options.slice(2)],
    ["derivatives-vix", "VKOSPI", ["vkospi"]],
    ["derivatives-program", "프로그램 차익 · 비차익 순매수", program],
  ];
  const monthlyAverages = ["index_futures_daily_average_monthly", "index_option_call_daily_average_monthly", "index_option_put_daily_average_monthly"];
  const monthlyAmounts = ["index_option_call_turnover_monthly", "index_option_put_turnover_monthly"];
  const monthlyVolume = {
    span: "span-4",
    subtitle: "ECOS 월별 체결 계약 수 · 만기 구분 없이 공표",
    footnote: "관측일은 보고월 말일입니다. 미결제약정과 투자자 포지션을 뜻하지 않습니다.",
  };
  const published = findSeries(monthlyFutures);
  return [
    renderPersonalKrx(),
    create("article", { className: "card card-pad span-12" },
      create("h3", { text: "한국 파생상품 공표 현황" }),
      create("p", { text: "주가지수선물 거래량 · 최근 공표월 " + (published?.asOf?.slice(0,7) || "미확보") +
        " · 마지막 조회 " + timestamp(published?.lastAttemptAt) + " (한국시간)" }),
      create("p", { className: "meta" }, "국내 원천은 매시 17분에 조회하도록 예약되어 있습니다. 월간 거래량은 한국은행의 새 통계가 공표되면 바뀝니다. ",
        sourceLink("한국은행 ECOS", published?.source?.url))),
    chart(spec("derivatives-monthly-futures", "월별 주가지수선물 거래량", [monthlyFutures], monthlyVolume)),
    chart(spec("derivatives-monthly-options", "월별 주가지수옵션 콜·풋 거래량", monthlyOptions, monthlyVolume)),
    chart(spec("derivatives-monthly-pcr", "월별 주가지수옵션 거래량 PCR", [monthlyPcr], {
      span: "span-4", allowIndexed: false,
      subtitle: "같은 달 풋 체결 계약 수 ÷ 콜 체결 계약 수",
      footnote: "관측일은 보고월 말일입니다. 월별 합계는 만기 구분 없이 공표됩니다.",
    })),
    chart(spec("derivatives-monthly-average", "거래일당 평균 거래량 · 월별 공표", monthlyAverages, {
      allowIndexed: false, subtitle: "각 보고월의 일평균 계약 수 · 일별 관측 시계열이 아닙니다." })),
    chart(spec("derivatives-monthly-amounts", "옵션 콜·풋 거래대금 · 월", monthlyAmounts, {
      allowIndexed: false, subtitle: "체결된 옵션 거래대금 · 선물 명목 계약금액과 별도" })),
    chart(spec("derivatives-monthly-notional", "선물 계약금액 · 월", ["index_futures_notional_monthly"], {
      subtitle: "명목 계약금액 · 실제 유입 자금이나 순매수 금액이 아닙니다." })),
    chart(spec("derivatives-monthly-amount-pcr", "옵션 거래대금 풋/콜 · 월", ["index_option_turnover_pcr_monthly"], {
      allowIndexed: false, subtitle: "같은 달 풋 거래대금 ÷ 콜 거래대금 · 계약 수 기준 PCR과 별도" })),
    renderSeriesTable("선물·옵션 월별 공표 자료", [monthlyFutures, ...monthlyOptions, monthlyPcr, ...monthlyAverages,
      ...monthlyAmounts, "index_futures_notional_monthly", "index_option_turnover_pcr_monthly"], state.dashboard),
    create("details", { className: "card card-pad span-12" }, create("summary", { text: "공개 일별 지표의 출처와 연결 상태" }),
      renderAvailability("일별 선물·옵션 · 연결 상태", dailyIds, state.dashboard, {
      message: "일별 미결제약정·투자자 포지션·VKOSPI에는 공개 제공이 허용된 별도 원천이 필요합니다. 위의 월별 거래 통계로 대신 계산하지 않습니다. 각 항목의 원천과 필요한 자료를 아래에 표시합니다.",
    })),
    ...dailyCards.filter(([, , ids]) => ids.some((id) => findSeries(id)?.points?.length)).map(([key, title, ids]) => chart(spec(key, title, ids, { allowIndexed: false }))),
  ];
}

function macro() {
  const rates = ["kr3y", "kr10y", "kr_cd91", "kr_aa3y", "kr_base_rate", "kr_rp"];
  const us = ["us2y", "us10y"];
  const spreads = ["kr_term_spread", "kr_credit_spread", "kr_us10y_spread"];
  const conditions = ["kr_m2", "kr_cpi", "kr_gdp", "dxy", "usd_broad"];
  const known = (ids) => ids.filter((id) => state.dashboard.series[id]);
  return [
    chart(spec("macro-fx", "원화 환율", FX, { exclusive: true })),
    chart(spec("macro-dollar", "달러 지수", known(["dxy", "usd_broad"]))),
    chart(spec("macro-rates", "국내 금리", rates)),
    chart(spec("macro-usrates", "미국 국채금리", us)),
    chart(spec("macro-spread", "장단기·신용·한미 금리차", known(spreads), { allowIndexed: false })),
    chart(spec("macro-cds", "한국 5년 CDS 프리미엄", ["kr_cds"], { allowIndexed: false,
      subtitle: "국가 신용위험에 대한 시장의 보험료 · bp", footnote: "금융위원회 오후 보고서의 전 영업일 관측값입니다. 100bp는 연 1%포인트입니다." })),
    growthChart("macro-money-growth", "통화량·물가 증가율", [["kr_m2", "M2 증가율"], ["kr_cpi", "소비자물가 상승률"]], {
      subtitle: "월별 · 전년동월비 · M2는 원계열 평잔",
      footnote: "두 증가율의 차이는 물가 상승을 뺀 통화 증가의 대략적인 크기입니다.",
    }),
    renderCorrelations(state.research?.correlations || [], state.research?.features || []),
    renderSeriesTable("매크로 자료", [...FX, ...rates, ...us, ...known(spreads), "kr_cds", ...known(conditions)], state.dashboard),
    renderMetrics("매크로 분포", state.research?.features || [], ["fxChange20", "creditSpread", "rv20"]),
  ];
}

const pagesById = {
  overview, flows, liquidity, breadth, valuation: valuations, derivatives, macro,
  backtest: () => renderBacktest(state.research, {}, true),
  etf: () => renderEtf(state.etf, state.etfError, state.etfReturns, state.etfReturnsError, state.etfOverlap,
    state.etfIntelligence, state.etfCapital, state.etfManagers, state.etfStudy),
  "us-derivatives": () => renderUsDerivatives(usData, usError, chart, () => loadUs(true)),
  charts: () => allChartSpecs.map(chart),
};

const HOUR = 60 * 60 * 1000;
let usData = null, usError = null, usLoading = false, nextUsRead = 0;
let marketLoading = false, nextMarketRead = 0, marketRefreshError = null, loadedMarketVersion = null;
let etfLoading = false, nextEtfRead = 0;
let publication = null, publicationRequest = null, nextPublicationRead = 0;

function checkPublication() {
  if (publicationRequest) return publicationRequest;
  if (Date.now() < nextPublicationRead) return;
  nextPublicationRead = Date.now() + 60000;
  publicationRequest = fetchData("data/publication.json", data =>
    ["market", "etf", "us"].every(key => /^[0-9a-f]{64}$/.test(data?.[key]))).then(({ value }) => {
    if (!value) return;
    if (publication && publication.market !== value.market) nextMarketRead = 0;
    if (publication && publication.etf !== value.etf) nextEtfRead = 0;
    if (publication && publication.us !== value.us) nextUsRead = 0;
    publication = value;
  }).finally(() => { publicationRequest = null; });
  return publicationRequest;
}

function refreshCurrentView() {
  const panel = byId("view");
  const active = document.activeElement;
  const editable = panel.contains(active) && active.matches("input:not([type=file]),select,textarea");
  const index = editable ? [...panel.querySelectorAll("input:not([type=file]),select,textarea")].indexOf(active) : -1;
  const cursor = editable && active.selectionStart != null ? [active.selectionStart, active.selectionEnd] : null;
  renderView();
  if (index >= 0) {
    const replacement = panel.querySelectorAll("input:not([type=file]),select,textarea")[index];
    if (replacement?.type === active.type && replacement.getAttribute("aria-label") === active.getAttribute("aria-label")) {
      replacement.focus({ preventScroll: true });
      if (cursor) replacement.setSelectionRange(...cursor);
    }
  }
}

async function loadUs(force = false) {
  if (usLoading || (!force && Date.now() < nextUsRead)) return;
  usLoading = true;
  const result = await fetchData(publicFile("us-derivatives", publication?.us), data => data?.schemaVersion === 1 &&
    ["spx_options", "sp500_futures", "nasdaq100_futures"].every(id => Array.isArray(data.series?.[id]?.points)));
  usLoading = false;
  const changed = !usData || usData.attemptedAt !== result.value?.attemptedAt || usError !== result.error;
  usData = result.value || usData;
  usError = result.error;
  nextUsRead = Date.now() + (result.error ? 60000 : HOUR);
  if (state.page === "us-derivatives" && !state.busy && (changed || !usData)) {
    updateRangeBounds();
    refreshCurrentView();
  }
}

function publicFile(name, version) {
  return "data/" + name + ".json" + (version ? "?v=" + encodeURIComponent(version) : "");
}

function dashboardFile(version) {
  return fetchData(publicFile("dashboard", version), data => data?.schemaVersion === 1 && data.series &&
    Array.isArray(data.catalog) && Array.isArray(data.diagnostics));
}

async function refreshOpenMarket() {
  if (state.busy || document.hidden) return;
  await checkPublication();
  if (state.page === "us-derivatives") void loadUs();
  if (state.page === "etf") void loadEtfs();
  if (marketLoading || Date.now() < nextMarketRead) return;
  marketLoading = true;
  const version = publication?.market;
  const [result, intraday] = await Promise.all([dashboardFile(version), intradayFile(version)]);
  marketLoading = false;
  nextMarketRead = version !== publication?.market ? 0 : Date.now() + (result.error || intraday.error ? 60000 : HOUR);
  const previousError = marketRefreshError;
  marketRefreshError = result.error || intraday.error;
  const availabilityChanged = intraday.value && JSON.stringify(state.intraday) !== JSON.stringify(intraday.value);
  if (intraday.value) {
    state.intraday = intraday.value;
    state.errors = state.errors.filter(message => !message.startsWith("intraday-status.json"));
  }
  const marketChanged = result.value && (result.value.generatedAt !== state.dashboard.generatedAt || version !== loadedMarketVersion);
  if (marketChanged) {
    loadedMarketVersion = version;
    state.dashboard = result.value;
    state.errors = state.errors.filter(message => !message.startsWith("dashboard.json"));
    rebuildAnalysis();
    renderShellData();
  } else {
    if (previousError !== marketRefreshError) renderDataWarnings();
  }
  if ((availabilityChanged || marketChanged || previousError !== marketRefreshError) &&
      byId("drawer").open && byId("dialog-title").textContent === "데이터 상태") openStatus();
  if (marketChanged && state.page !== "us-derivatives" && state.page !== "etf") {
    updateRangeBounds();
    refreshCurrentView();
  }
}

function intradayFile(version) {
  return fetchData(publicFile("intraday-status", version), data => data?.schemaVersion === 1 && typeof data.status === "string");
}

async function loadEtfs() {
  if (etfLoading || Date.now() < nextEtfRead) return;
  etfLoading = true;
  const [result, performance, overlap, intelligence, capital, managers, study] = await Promise.all([
    fetchData("data/etf-changes.json", data => data?.schemaVersion === 1 && Array.isArray(data.etfs)),
    fetchData("data/etf-returns.json", data => data?.schemaVersion === 1 && data.funds && typeof data.funds === "object"),
    fetchData("data/etf-overlap.json", data =>
      data?.schemaVersion === 1 && ["day", "week", "month"].every(key => Array.isArray(data.periods?.[key]?.items))),
    fetchData("data/etf-intelligence.json", data => Array.isArray(data?.signals) && !!data.stocks),
    fetchData("data/etf-capital.json", data => !!data?.funds),
    fetchData("data/etf-managers.json", data => !!data?.funds),
    fetchData("data/etf-signal-study.json", data => Array.isArray(data?.rows) && !!data.stocks),
  ]);
  const files = [["etf", result], ["etfReturns", performance], ["etfOverlap", overlap],
    ["etfIntelligence", intelligence], ["etfCapital", capital], ["etfManagers", managers], ["etfStudy", study]];
  const error = files.map(([, file]) => file.error).filter(Boolean).join(" ") || null;
  nextEtfRead = Date.now() + (error ? 60000 : HOUR);
  let changed = error !== state.etfError || !state.etf;
  for (const [key, file] of files) {
    if (!file.value) continue;
    changed ||= JSON.stringify(state[key]) !== JSON.stringify(file.value);
    state[key] = file.value;
  }
  state.etfReturnsError = performance.error;
  state.etfError = error;
  etfLoading = false;
  if (state.page === "etf" && changed) refreshCurrentView();
}

const observationLabels = {
  overview: [["코스피", "kospi"], ["환율", "usdkrw"]],
  flows: [["기관", "institution_net"], ["외국인", "foreign_net"], ["개인", "individual_net"]],
  liquidity: [["예탁금", "deposit"], ["CMA", "cma"], ["MMF", "mmf"], ["M2 월별", "kr_m2"]],
  breadth: [["등락 종목", "breadth_total"], ["52주 신고가", "breadth_high52"]],
  valuation: [["종목 PER 중앙값", "kospi_pe_ttm_median"], ["코스피 PER 월별", "kospi_per_monthly"], ["가격 반영 추정", "kospi_per_price_estimate"]],
  derivatives: [["공개 지수선물 거래량", "index_futures_volume_monthly"], ["공개 지수옵션 풋/콜", "index_option_volume_pcr_monthly"]],
  macro: [["원/달러", "usdkrw"], ["국고채 3년", "kr3y"], ["미 국채 10년", "us10y"]],
  charts: [["코스피", "kospi"], ["예탁금", "deposit"], ["원/달러", "usdkrw"]],
};

function pageObservationDates() {
  if (state.page === "backtest") return state.research?.asOf ? ["분석 기준 " + state.research.asOf] : [];
  if (state.page === "us-derivatives") {
    return [["S&P 500 옵션 일별", "spx_options"], ["S&P 500 선물 포지션 주간", "sp500_futures"],
      ["나스닥 선물 포지션 주간", "nasdaq100_futures"]].map(([label,id]) => label + " " + (usData?.series[id]?.asOf || "미확인"));
  }
  return (observationLabels[state.page] || []).map(([label,id]) => {
    const line=findSeries(id);
    if (state.page==="derivatives" && line?.asOf) return label+" "+line.asOf.slice(0,7)+" 월간";
    return label+" "+(line?.asOf || "미확인");
  });
}

function renderView() {
  const panel = byId("view");
  updateIntradayPanel();
  destroyPlots(panel);
  clearSharedDate();
  const page = PAGES[state.page];
  byId("page-title").textContent = page.label;
  byId("page-description").textContent = page.description;
  const observations = byId("page-observations");
  const dates = pageObservationDates();
  observations.hidden = !dates.length;
  observations.textContent = dates.length ? "관측 기준일  " + dates.join("  ·  ") : "";
  panel.setAttribute("aria-labelledby", "tab-" + state.page);
  const waitingForEtfs = state.page === "etf" && etfLoading && !state.etf;
  const waitingForUs = state.page === "us-derivatives" && usLoading && !usData;
  panel.setAttribute("aria-busy", String(state.busy || waitingForEtfs || waitingForUs));
  byId("time-toolbar").hidden = state.page === "etf" || state.page === "backtest";
  byId("scale-mode").hidden = byId("time-toolbar").hidden;
  byId("config-open").hidden = state.page !== "overview" && state.page !== "backtest";
  byId("view-modes").hidden = byId("scale-mode").hidden && byId("config-open").hidden;
  if (state.busy || waitingForEtfs || waitingForUs) {
    const waiting = empty(waitingForEtfs ? "운용사별 보유종목을 불러오는 중입니다." : "데이터를 불러오는 중입니다.");
    waiting.classList.add("span-12");
    panel.replaceChildren(waiting);
  } else {
    panel.replaceChildren(...[pagesById[state.page]()].flat().filter(Boolean));
  }
  renderRangeControls();
}

function updateIntradayPanel() {
  const panel = byId("intraday-panel");
  const details = byId("intraday-fx");
  const container = byId("intraday-fx-chart");
  panel.hidden = state.page !== "overview";
  if (panel.hidden) details.open = false;
  if (!details.open) {
    container.replaceChildren();
    return;
  }
  const chartTheme = document.documentElement.dataset.theme;
  if (container.firstElementChild?.dataset.theme === chartTheme) return;
  // Load the provider's hosted iframe on its own origin, outside the dashboard's personal data store.
  const options = {
    symbol: "FX_IDC:USDKRW", interval: "5", timezone: "Asia/Seoul", theme: chartTheme,
    autosize: true, allow_symbol_change: false, hide_side_toolbar: true, withdateranges: true,
    utm_source: location.hostname, utm_medium: "widget_new", utm_campaign: "advanced-chart",
    "page-uri": location.host + location.pathname,
  };
  const src = "https://www.tradingview-widget.com/embed-widget/advanced-chart/?locale=kr#" + encodeURIComponent(JSON.stringify(options));
  container.replaceChildren(create("iframe", { src, title: "TradingView 원/달러 환율 5분봉", "data-theme": chartTheme }));
}

function fullBounds() {
  if (state.page === "us-derivatives") {
    const bounds = usBounds(usData);
    if (bounds) return bounds;
  }
  const active = [...Object.values(state.dashboard.series), ...Object.values(personal.series || {})].filter(series => series.points.length);
  if (!active.length) return { from: koreaDate(), to: koreaDate() };
  return {
    from: active.map((line) => line.points[0].date).sort()[0],
    to: active.map((line) => line.points.at(-1).date).sort().at(-1),
  };
}

function updateRangeBounds() {
  state.bounds = fullBounds();
  const { from, to } = state.bounds;
  if (state.preset || !state.range || state.range.to < from || state.range.from > to) {
    state.preset ||= "1Y";
    const months = presets[state.preset];
    state.range = { from: months ? [from, monthCutoff(to, months)].sort().at(-1) : from, to };
  } else {
    state.range = { from: state.range.from < from ? from : state.range.from, to: state.range.to > to ? to : state.range.to };
  }
}

function monthCutoff(end, months) {
  const base = new Date(end + "T00:00:00Z");
  const targetMonth = new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth() - months, 1));
  const lastDay = new Date(Date.UTC(targetMonth.getUTCFullYear(), targetMonth.getUTCMonth() + 1, 0)).getUTCDate();
  targetMonth.setUTCDate(Math.min(base.getUTCDate(), lastDay));
  return targetMonth.toISOString().slice(0, 10);
}

function selectRange(id) {
  if (!state.bounds) return;
  state.preset = id;
  updateRangeBounds();
  renderView();
}

function applyCustomRange(from, to, options = {}) {
  if (!state.bounds || from > to || !valid(toDay(from)) || !valid(toDay(to))) return;
  const f = from < state.bounds.from ? state.bounds.from : from;
  const t = to > state.bounds.to ? state.bounds.to : to;
  if (f > t) return;
  state.preset = null;
  state.range = { from: f, to: t };
  byId("date-form").hidden = true;
  byId("range-edit").setAttribute("aria-expanded", "false");
  if (options.interactive) renderRangeControls();
  else renderView();
}

function renderRangeControls() {
  for (const button of byId("range-buttons").children) {
    button.setAttribute("aria-pressed", String(button.dataset.range === state.preset));
    button.disabled = !state.range;
  }
  byId("period-label").textContent = state.range ? state.range.from + " ~ " + state.range.to : "";
  byId("range-edit").disabled = !state.range;
}

function openDialog(title, content) {
  const drawer = byId("drawer");
  const body = byId("dialog-body");
  destroyPlots(body);
  byId("dialog-title").textContent = title;
  body.replaceChildren(content);
  if (!drawer.open) drawer.showModal();
}

function configFromStorage(defaults) {
  const config = structuredClone(defaults);
  let saved;
  try { saved = JSON.parse(readPreference("kr-market-weights")); } catch { return config; }
  for (const [id, weights] of Object.entries(config.weights)) {
    for (const key of Object.keys(weights)) {
      const value = saved?.[id]?.[key];
      if (valid(value) && value >= 0 && value <= 100) weights[key] = value;
    }
    if (!Object.values(weights).some((value) => value > 0)) config.weights[id] = { ...defaults.weights[id] };
  }
  return config;
}

function rebuildAnalysis() {
  if (!state.analytics || !state.config) return;
  try {
    state.research = state.analytics.buildResearch(state.dashboard, state.config);
    state.previousResearch = null;
  } catch {
    state.research = null;
    const message = "연구 지표 계산 중 오류가 발생했습니다.";
    if (!state.errors.includes(message)) state.errors.push(message);
  }
}

function openSettings() {
  if (!state.config) {
    openDialog("가중치 설정", empty("연구 모듈을 아직 불러올 수 없습니다."));
    return;
  }
  const labels = Object.fromEntries((state.research?.features || []).map((item) => [item.id, item.label]));
  const form = create("form", { className: "config-form" }, create("p", { className: "meta",
    text: "가중치는 확보된 지표 내에서 비례 적용합니다. 입력한 값은 이 브라우저에 저장됩니다." }));
  const inputs = new Map();
  for (const [id, weights] of Object.entries(state.config.weights)) {
    const grid = create("div", { className: "config-grid" });
    const values = new Map();
    for (const [key, value] of Object.entries(weights)) {
      const input = create("input", { type: "number", min: 0, max: 100, step: "any", required: true, value });
      grid.append(create("label", { className: "field" }, labels[key] || key, input));
      values.set(key, input);
    }
    inputs.set(id, values);
    form.append(create("fieldset", { className: "field-group config-section" }, create("legend", { text: SCORE_LABELS[id] || id }), grid));
  }
  const note = create("p", { className: "field-error", role: "status" });
  const reset = create("button", { type: "button", className: "button", text: "기본값 불러오기" });
  const apply = create("button", { type: "submit", className: "button primary", text: "적용" });
  form.append(note, create("div", { className: "action-row" }, apply, reset));
  reset.addEventListener("click", () => {
    for (const [id, values] of inputs) {
      for (const [key, input] of values) input.value = state.analytics.DEFAULT_CONFIG.weights[id][key];
    }
    note.textContent = "";
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const weights = {};
    for (const [id, values] of inputs) {
      weights[id] = Object.fromEntries([...values].map(([key, input]) => [key, input.valueAsNumber]));
      if (!Object.values(weights[id]).some((value) => value > 0)) {
        note.textContent = (SCORE_LABELS[id] || id) + " 점수의 가중치를 하나 이상 입력하세요.";
        return;
      }
    }
    state.config = { ...state.config, weights };
    setPreference("kr-market-weights", JSON.stringify(weights));
    rebuildAnalysis();
    byId("drawer").close();
    renderShellData();
    renderView();
  });
  openDialog("가중치 설정", form);
}

function renderMethods() {
  const notes = state.research?.notes || [];
  const node = create("div", {},
    create("h3", { text: "관측일과 데이터 가용성" }),
    create("p", { text: "시장 수치는 일별 계열의 최근 관측값입니다. 지수는 출처 하나의 이력을 사용합니다. 관측일, 시도 시각, 출처와 라이선스는 데이터 상태에서 확인할 수 있습니다." }),
    create("h3", { text: "차트 조작" }),
    create("p", { text: "차트를 클릭하고 휠로 확대·축소한 뒤, 좌우로 드래그해 다른 날짜를 봅니다. ‘최신으로’ 또는 End 키를 누르면 확대 폭을 유지한 채 마지막 관측일로 이동합니다. ‘구간 선택’은 드래그한 기간을 확대합니다. Home은 전체 기간, Esc는 확대 조작 해제입니다. 기준 100은 표시 구간의 첫 값을 100으로 환산합니다." }),
    create("h3", { text: "점수와 백테스트" }),
    create("p", { text: "점수는 확보된 지표의 과거 분포와 가중치를 이용한 시장 관측값입니다. 백테스트의 표본 수, 가용시점 가정, 불확실성 범위는 백테스트 메뉴에 있습니다." }),
    ...(Array.isArray(notes) ? notes.filter((note) => typeof note === "string").map((note) => create("p", {
      className: "meta", text: note.replaceAll("판단 보류", "분석 자료 부족").replaceAll("판단보류", "분석 자료 부족"),
    })) : []),
  );
  const status = create("button", { type: "button", className: "text-button", text: "지표별 출처 및 수집 상태" });
  status.addEventListener("click", openStatus);
  node.append(status);
  return node;
}

function openStatus() {
  const body = byId("dialog-body");
  const reopen = byId("drawer").open && byId("dialog-title").textContent === "데이터 상태";
  const search = reopen ? body.querySelector("input[type=search]")?.value : "";
  const scope = reopen ? body.querySelector("select")?.value : "";
  const focusTag = reopen && body.contains(document.activeElement) ? document.activeElement.tagName : "";
  openDialog("데이터 상태", renderStatus(state.dashboard, {
    errors: [...state.errors, marketRefreshError].filter(Boolean), intraday: state.intraday, freshness: freshnessNotice(),
  }));
  if (reopen) {
    const field = body.querySelector("input"), select = body.querySelector("select");
    field.value = search || "";
    select.value = scope || "";
    field.dispatchEvent(new Event("input"));
    if (focusTag === "INPUT" || focusTag === "SELECT") (focusTag === "INPUT" ? field : select).focus({ preventScroll: true });
  }
}

const koreaCalendar = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" });

function freshnessNotice() {
  const today = koreaDate();
  const todayDay = toDay(today);
  const generatedAt = Date.parse(state.dashboard.generatedAt);
  const fileDate = valid(generatedAt) ? koreaCalendar.format(new Date(generatedAt)) : null;
  const indexDate = findSeries("kospi")?.points?.at(-1)?.date;
  const checks = [["파일 생성일", fileDate, 2], ["코스피 최근 관측일", indexDate, 4]];
  const aged = checks.flatMap(([label, date, limit]) => {
    const age = date ? todayDay - toDay(date) : 0;
    return age > limit ? [label + " " + date + " (" + age + "일 전)"] : [];
  });
  return aged.length ? "갱신 지연 여부 확인 · " + today + " (한국 날짜) 기준 " + aged.join(" · ") : null;
}

function renderDataWarnings() {
  const statuses = headlineEntries().map(([id]) => seriesFreshness(findSeries(id)).code);
  const attention = statuses.filter((status) => status !== "current").length;
  const messages = [freshnessNotice(), ...state.errors, marketRefreshError && "시간별 자료 재조회가 지연되어 마지막으로 읽은 자료를 표시합니다."].filter(Boolean);
  const publication = byId("last-updated");
  publication.classList.toggle("warning-text", attention > 0 || messages.length > 0);
  const warning = byId("load-warning");
  warning.hidden = !messages.length;
  warning.textContent = messages.join(" ");
}

function renderShellData() {
  byId("market-tiles").replaceChildren(...headlineEntries().map(([id, label]) => appendHeadline(id, label)));
  byId("last-updated").textContent = state.dashboard.generatedAt
    ? "매시 17분 조회 예정 · 파일 생성 " + timestamp(state.dashboard.generatedAt) + " KST" : "기존 보관 자료";
  renderDataWarnings();
}

function selectPage(page, changeUrl) {
  const previousPage = state.page;
  state.page = Object.hasOwn(PAGES, page) ? page : "overview";
  if (state.page === "us-derivatives") void loadUs();
  if (state.page === "breadth") void loadBreadthHistory();
  if (!state.busy && previousPage !== state.page && [previousPage, state.page].includes("us-derivatives")) updateRangeBounds();
  if (state.page === "flows" || state.page === "charts") void personal.refresh();
  if (state.page === "derivatives") void refreshPersonalKrx();
  if (state.page === "etf") void loadEtfs();
  if (!state.busy) void refreshOpenMarket();
  if (changeUrl && location.hash !== "#" + state.page) history.replaceState(null, "", "#" + state.page);
  for (const tab of byId("navigation").children) {
    const active = tab.dataset.page === state.page;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    if (active) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  renderView();
}

function initializeControls() {
  const tabs = byId("navigation");
  for (const [id, page] of Object.entries(PAGES)) {
    const tab = create("button", { type: "button", role: "tab", id: "tab-" + id, text: page.label,
      className: "nav-button" + (id === "etf" ? " etf-nav" : ""),
      "data-page": id, "aria-controls": "view" });
    tab.addEventListener("click", () => selectPage(id, true));
    tabs.append(tab);
  }
  tabs.addEventListener("keydown", (event) => {
    const buttons = [...tabs.children];
    const index = buttons.indexOf(event.target);
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (index < 0 || (!move && event.key !== "Home" && event.key !== "End")) return;
    event.preventDefault();
    const target = move ? (index + move + buttons.length) % buttons.length : event.key === "Home" ? 0 : buttons.length - 1;
    selectPage(buttons[target].dataset.page, true);
    buttons[target].focus();
  });
  window.addEventListener("hashchange", () => selectPage(location.hash.slice(1), false));

  for (const id of Object.keys(presets)) {
    const button = create("button", { type: "button", text: id, "data-range": id, "aria-pressed": String(id === state.preset) });
    button.addEventListener("click", () => selectRange(id));
    byId("range-buttons").append(button);
  }
  const dateForm = byId("date-form");
  byId("range-edit").addEventListener("click", () => {
    dateForm.hidden = !dateForm.hidden;
    byId("range-edit").setAttribute("aria-expanded", String(!dateForm.hidden));
    if (dateForm.hidden) return;
    for (const name of ["from", "to"]) {
      dateForm.elements[name].min = state.bounds.from;
      dateForm.elements[name].max = state.bounds.to;
      dateForm.elements[name].value = state.range[name];
    }
    byId("date-error").textContent = "";
    dateForm.elements.from.focus();
  });
  dateForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const from = dateForm.elements.from.value;
    const to = dateForm.elements.to.value;
    if (from > to) {
      byId("date-error").textContent = "종료일은 시작일과 같거나 뒤여야 합니다.";
      return;
    }
    applyCustomRange(from, to);
    byId("range-edit").focus();
  });

  byId("scale-mode").addEventListener("click", (event) => {
    const scale = event.target.dataset.scale;
    if (!scale) return;
    state.indexed = scale === "indexed";
    for (const button of byId("scale-mode").children) button.setAttribute("aria-pressed", String(button.dataset.scale === scale));
    renderView();
  });
  byId("theme-toggle").addEventListener("click", () => {
    theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    setPreference("kr-market-theme", theme);
    renderTheme();
    renderView();
  });
  systemTheme.addEventListener("change", () => {
    if (theme) return;
    renderTheme();
    renderView();
  });
  byId("intraday-fx").addEventListener("toggle", updateIntradayPanel);
  // 브리핑 항목은 해당 메뉴로 이동한 뒤 화면을 메뉴 제목으로 올린다. 수정키 클릭은 브라우저 기본 동작을 따른다.
  byId("view").addEventListener("click", (event) => {
    const link = event.target.closest?.("a.briefing-item");
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const page = link.getAttribute("href").slice(1);
    if (!Object.hasOwn(PAGES, page)) return;
    event.preventDefault();
    selectPage(page, true);
    document.querySelector(".page-heading")?.scrollIntoView({ block: "start" });
  });
  byId("data-status").addEventListener("click", openStatus);
  byId("load-warning").setAttribute("role", "status");
  window.addEventListener("focus", () => {
    if (!state.busy) renderDataWarnings();
  });
  byId("config-open").addEventListener("click", openSettings);
  byId("method-open").addEventListener("click", () => openDialog("산식과 데이터 출처", renderMethods()));
  byId("drawer").addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    byId("drawer").close();
  });
  byId("drawer").addEventListener("close", () => {
    const body = byId("dialog-body");
    destroyPlots(body);
    body.replaceChildren();
    clearSharedDate();
  });
  renderTheme();
  selectPage(location.hash.slice(1), false);
}

async function main() {
  initializeControls();
  void personal.restore();
  function refreshVisibleFlows() {
    if (!document.hidden && ["flows", "charts"].includes(state.page)) void personal.refresh();
    if (!document.hidden && state.page === "derivatives") void refreshPersonalKrx();
  }
  window.addEventListener("focus", refreshVisibleFlows);
  document.addEventListener("visibilitychange", refreshVisibleFlows);
  window.setInterval(refreshVisibleFlows, 60000);
  window.addEventListener("focus", refreshOpenMarket);
  document.addEventListener("visibilitychange", refreshOpenMarket);
  window.setInterval(refreshOpenMarket, 60000);
  await checkPublication();
  const version = publication?.market;
  const [dashboard, intraday, analytics] = await Promise.all([
    dashboardFile(version),
    intradayFile(version),
    import("./lib/analytics.mjs").catch(() => null),
  ]);
  state.dashboard = dashboard.value || await loadOriginalData();
  loadedMarketVersion = version;
  nextMarketRead = Date.now() + (dashboard.error || intraday.error ? 60000 : HOUR);
  state.intraday = intraday.value;
  state.analytics = analytics;
  state.errors = [dashboard.error && dashboard.error + " 기존 보관 자료를 표시합니다.",
    intraday.error, !analytics && "연구 모듈을 불러오지 못했습니다.",
    !globalThis.Chart && "차트 모듈을 불러오지 못했습니다."].filter(Boolean);
  if (analytics) {
    state.config = configFromStorage(analytics.DEFAULT_CONFIG);
    rebuildAnalysis();
  }
  state.bounds = fullBounds();
  state.busy = false;
  renderShellData();
  selectRange(state.preset);
}

main().catch(() => {
  const warning = byId("load-warning");
  warning.hidden = false;
  warning.textContent = "대시보드 표시 중 오류가 발생했습니다. 페이지를 새로고침해 다시 불러와 주세요.";
  byId("view").setAttribute("aria-busy", "false");
});
