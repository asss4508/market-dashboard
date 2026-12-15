import { create, format, quantity, signed, toDay, valid } from "./dom.mjs";
import { SCORE_LABELS } from "./market.mjs";

// 매일 확인할 지표. change: 직전 관측 대비 변화율(pct) 또는 차이(diff)를 1년 분포와 비교.
// level: 값 자체(순매수·거래대금처럼 흐름 지표)를 1년 분포와 비교. extreme: 52주 최고·최저 확인.
export const WATCH = [
  { id: "kospi", label: "코스피", page: "charts", mode: "pct", extreme: true },
  { id: "kosdaq", label: "코스닥", page: "charts", mode: "pct", extreme: true },
  { id: "usdkrw", label: "원/달러", page: "macro", mode: "pct", extreme: true },
  { id: "jpykrw100", label: "원/엔(100엔)", page: "macro", mode: "pct", extreme: true },
  { id: "kr3y", label: "국고채 3년", page: "macro", mode: "diff", extreme: true },
  { id: "kr10y", label: "국고채 10년", page: "macro", mode: "diff", extreme: true },
  { id: "us2y", label: "미국채 2년", page: "macro", mode: "diff", extreme: true },
  { id: "us10y", label: "미국채 10년", page: "macro", mode: "diff", extreme: true },
  { id: "kr_credit_spread", label: "회사채 신용스프레드", page: "macro", mode: "diff", extreme: true },
  { id: "kr_us10y_spread", label: "한미 10년 금리차", page: "macro", mode: "diff", extreme: true },
  { id: "usd_broad", label: "연준 광의 달러지수", page: "macro", mode: "pct", extreme: true },
  { id: "deposit", label: "투자자예탁금", page: "liquidity", mode: "pct", extreme: true },
  { id: "credit_kospi", label: "코스피 신용융자", page: "liquidity", mode: "pct", extreme: true },
  { id: "credit_kosdaq", label: "코스닥 신용융자", page: "liquidity", mode: "pct", extreme: true },
  { id: "forced_sales", label: "반대매매 금액", page: "liquidity", mode: "level" },
  { id: "mmf", label: "MMF 순자산", page: "liquidity", mode: "pct", extreme: true },
  { id: "foreign_net_ecos", label: "외국인 순매수", page: "flows", mode: "level" },
  { id: "kospi_turnover", label: "코스피 거래대금", page: "flows", mode: "level" },
  { id: "kosdaq_turnover", label: "코스닥 거래대금", page: "flows", mode: "level" },
  { id: "breadth_up_pct", label: "상승 종목 비율", page: "breadth", mode: "level" },
];

const WINDOW = 252;
const MIN_HISTORY = 60;
const NOTABLE_Z = 1.5;
const STALE_DAYS = 7;

function stats(values) {
  const n = values.length;
  if (n < 2) return null;
  const mean = values.reduce((a, b) => a + b, 0) / n;
  const sd = Math.sqrt(values.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1));
  return sd > 0 ? { mean, sd } : null;
}

function change(mode, current, previous) {
  if (mode === "pct") return previous ? (current / previous - 1) * 100 : null;
  return current - previous;
}

// 단일 지표의 최신 관측을 과거 1년 분포와 비교한다. 자료가 부족하면 null.
export function assessSeries(line, spec) {
  const points = (line?.points || []).filter((p) => valid(p.value) && /^\d{4}-\d\d-\d\d$/.test(p.date));
  if (points.length < MIN_HISTORY + 2) return null;
  const last = points.at(-1), prior = points.at(-2);
  const window = points.slice(-(WINDOW + 2));
  let move, z;
  if (spec.mode === "level") {
    const base = stats(window.slice(0, -1).map((p) => p.value));
    if (!base) return null;
    move = last.value;
    z = (last.value - base.mean) / base.sd;
  } else {
    const changes = [];
    for (let i = 1; i < window.length - 1; i++) {
      const c = change(spec.mode, window[i].value, window[i - 1].value);
      if (valid(c)) changes.push(c);
    }
    const base = stats(changes);
    move = change(spec.mode, last.value, prior.value);
    if (!base || !valid(move)) return null;
    z = (move - base.mean) / base.sd;
  }
  let extreme = null;
  if (spec.extreme) {
    const history = points.slice(-WINDOW, -1).map((p) => p.value);
    if (history.length >= WINDOW - 1) {
      if (last.value > Math.max(...history)) extreme = "high";
      else if (last.value < Math.min(...history)) extreme = "low";
    }
  }
  return { ...spec, unit: line.unit, value: last.value, previous: prior.value, date: last.date, previousDate: prior.date, move, z, extreme };
}

function moveText(item) {
  if (item.mode === "level") return quantity(item.value, item.unit);
  if (item.mode === "pct") return signed(item.move, "%");
  // 금리(%)는 bp로 바꿔 읽기 쉽게 표시한다.
  if (item.unit === "%") return signed(item.move * 100, "bp", 1);
  return signed(item.move, item.unit, 2);
}

export function describe(item) {
  const parts = [];
  if (item.mode === "level") {
    parts.push(item.label + " " + moveText(item));
    parts.push("1년 평균 대비 " + (item.z > 0 ? "+" : "") + format(item.z, 1) + "σ");
  } else {
    parts.push(item.label + " " + quantity(item.value, item.unit) + " (" + moveText(item) + ")");
    parts.push("평소 일간 변동의 " + format(Math.abs(item.z), 1) + "배");
  }
  if (item.extreme === "high") parts.push("52주 최고");
  if (item.extreme === "low") parts.push("52주 최저");
  return parts;
}

// 변화가 큰 순서대로 정렬. 52주 최고·최저는 우선순위를 올린다.
export function buildBriefing(findSeries, research, previousResearch, today) {
  const assessed = WATCH.map((spec) => assessSeries(findSeries(spec.id), spec)).filter(Boolean);
  const latest = assessed.map((item) => item.date).sort().at(-1);
  const reference = today || latest;
  const fresh = assessed.filter((item) => reference && toDay(reference) - toDay(item.date) <= STALE_DAYS);
  const rank = (item) => Math.abs(item.z) + (item.extreme ? 2 : 0);
  const movers = fresh.map((item) => ({ ...item, notable: Math.abs(item.z) >= NOTABLE_Z || Boolean(item.extreme) }))
    .sort((a, b) => rank(b) - rank(a)).slice(0, 5);
  const notableCount = fresh.filter((item) => Math.abs(item.z) >= NOTABLE_Z || item.extreme).length;
  const scores = Object.entries(SCORE_LABELS).map(([id, label]) => {
    const value = research?.scores?.[id]?.value;
    const before = previousResearch?.scores?.[id]?.value;
    return { id, label, value, change: valid(value) && valid(before) ? value - before : null };
  });
  const regime = research?.regime, previousRegime = research?.previousRegime;
  const regimeChanged = regime?.id && previousRegime?.id && regime.id !== previousRegime.id ? { from: previousRegime.label, to: regime.label } : null;
  return { asOf: latest || null, movers, notableCount, checked: fresh.length, scores, regimeChanged };
}

// 마지막 관측일 이후를 지운 대시보드. 전일 점수를 다시 계산하는 데 쓴다.
export function dashboardBefore(dashboard, date) {
  const series = {};
  for (const [id, line] of Object.entries(dashboard.series)) {
    const points = line.points.filter((p) => p.date < date);
    series[id] = { ...line, points, asOf: points.at(-1)?.date || null };
  }
  return { ...dashboard, series };
}

export function etfHighlights(intelligence, limit = 3) {
  const stocks = intelligence?.stocks || {};
  return (intelligence?.signals || []).slice(0, limit).map((signal) => ({
    name: stocks[signal.code]?.name || signal.code,
    code: signal.code, changePp: signal.changePp, kind: signal.kind, reason: signal.reason,
    net1: stocks[signal.code]?.windows?.[1]?.net,
  }));
}

// ETF 탭과 같은 정의: 증가·감소는 1설정단위(CU)당 보유 수량의 변화다.
const KIND = { entry: "신규 편입", exit: "편출", increase: "수량 증가", decrease: "수량 감소" };

export function renderBriefing(briefing, options = {}) {
  const { etf, etfAsOf, etfError } = options;
  const card = create("article", { className: "card briefing span-12", id: "briefing", "aria-labelledby": "briefing-title" });
  card.append(create("div", { className: "briefing-head" },
    create("h3", { id: "briefing-title", text: "오늘의 브리핑" }),
    create("p", { className: "meta", text: briefing.asOf ? "최근 관측 " + briefing.asOf + " · 지표 " + briefing.checked + "개 점검" : "관측 자료 확인 중" })));

  const scoreRow = create("div", { className: "briefing-scores" });
  for (const score of briefing.scores) {
    // 전일 점수를 계산하는 동안에도 같은 자리를 차지해 카드 높이가 바뀌지 않게 한다.
    const delta = !valid(score.change) ? create("span", { className: "briefing-delta pending", "aria-hidden": "true", text: "\u00a0" })
      : Math.abs(score.change) >= 0.05
        ? create("span", { className: "briefing-delta " + (score.change > 0 ? "up" : "down"), text: (score.change > 0 ? "▲" : "▼") + format(Math.abs(score.change), 1) })
        : create("span", { className: "briefing-delta flat", text: "변화 없음" });
    scoreRow.append(create("div", { className: "briefing-score" },
      create("span", { className: "briefing-score-label", text: score.label }),
      create("strong", { text: valid(score.value) ? format(score.value, 1) : "N/A" }), delta));
  }
  if (briefing.regimeChanged) scoreRow.append(create("p", { className: "briefing-regime", text: "국면 변화 · " + briefing.regimeChanged.from + " → " + briefing.regimeChanged.to }));
  card.append(scoreRow);

  const columns = create("div", { className: "briefing-columns" });
  const moves = create("section", { className: "briefing-section" }, create("h4", { text: "변화가 큰 지표" }));
  if (briefing.movers.length) {
    moves.append(create("ul", { className: "briefing-list" }, briefing.movers.map((item) => {
      const [head, ...tags] = describe(item);
      const tone = item.mode === "level" ? (item.z > 0 ? "up" : "down") : item.move > 0 ? "up" : item.move < 0 ? "down" : "flat";
      return create("li", {}, create("a", { href: "#" + item.page, className: "briefing-item" + (item.notable ? " notable" : "") },
        create("span", { className: "briefing-dot " + tone, "aria-hidden": "true" }),
        create("span", { className: "briefing-text" }, create("strong", {}, head, item.notable && create("span", { className: "briefing-flag", text: "주목" })),
          create("small", { text: tags.join(" · ") + " · " + item.date })),
        create("span", { className: "briefing-go", "aria-hidden": "true", text: "›" })));
    })));
    moves.append(create("p", { className: "meta", text: briefing.notableCount
      ? "평소 변동 범위(±1.5σ)를 벗어났거나 52주 최고·최저인 지표 " + briefing.notableCount + "개"
      : "점검한 " + briefing.checked + "개 지표가 모두 평소 변동 범위(±1.5σ) 안에서 움직였습니다." }));
  } else {
    moves.append(create("p", { className: "meta", text: "비교할 수 있는 최근 관측이 없습니다." }));
  }
  columns.append(moves);

  const etfSection = create("section", { className: "briefing-section" }, create("h4", { text: "ETF 운용사 공통 조정" }));
  if (etf?.length) {
    etfSection.append(create("ul", { className: "briefing-list" }, etf.map((item) =>
      create("li", {}, create("a", { href: "#etf", className: "briefing-item", title: item.reason || null },
        create("span", { className: "briefing-dot " + (item.changePp > 0 ? "up" : item.changePp < 0 ? "down" : "flat"), "aria-hidden": "true" }),
        create("span", { className: "briefing-text" },
          create("strong", { text: item.name }),
          create("small", { text: [valid(item.changePp) && "비중 " + signed(item.changePp, "%p"), KIND[item.kind],
            valid(item.net1) && "운용사 순 " + (item.net1 > 0 ? "+" : "") + format(item.net1, 0) + "곳"].filter(Boolean).join(" · ") })),
        create("span", { className: "briefing-go", "aria-hidden": "true", text: "›" }))))));
    etfSection.append(create("p", { className: "meta", text: etfAsOf ? "공시 기준 " + etfAsOf : "\u00a0" }));
  } else if (!etf && !etfError) {
    // 불러오는 동안 도착할 세 행과 같은 높이를 미리 잡아 아래 콘텐츠가 밀리지 않게 한다.
    etfSection.append(create("ul", { className: "briefing-list", "aria-hidden": "true" }, [0, 1, 2].map(() =>
      create("li", {}, create("span", { className: "briefing-item skeleton" },
        create("span", { className: "briefing-dot" }),
        create("span", { className: "briefing-text" }, create("strong", { text: "\u00a0" }), create("small", { text: "\u00a0" })),
        create("span", { className: "briefing-go" }))))));
    etfSection.append(create("p", { className: "meta", role: "status", text: "ETF 공시를 불러오는 중입니다." }));
  } else {
    etfSection.append(create("p", { className: "meta", text: etf ? "오늘 선별된 공통 조정 종목이 없습니다."
      : etfError ? "ETF 공시를 불러오지 못했습니다. ETF 변화 메뉴에서 다시 확인할 수 있습니다." : "ETF 공시를 불러오는 중입니다." }));
  }
  columns.append(etfSection);
  card.append(columns);
  card.append(create("p", { className: "briefing-foot meta", text: "σ는 최근 1년(252개 관측) 분포의 표준편차입니다. 크게 움직였다는 뜻이며 방향의 좋고 나쁨을 판단하지 않습니다. 점수 변화는 직전 거래일 자료로 다시 계산한 값과의 차이입니다." }));
  return card;
}
