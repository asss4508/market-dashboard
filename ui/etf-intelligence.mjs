import { create, direction, format, sourceLink, table, valid } from "./dom.mjs";
import { etfPercent } from "./etf-format.mjs";
import { holdingsTrigger } from "./etf-holdings.mjs";
import { chartCard, destroyPlots } from "./charts.mjs";

const views = [
  ["daily", "오늘의 핵심", "Daily Signal"], ["sector", "산업별 자금", "Sector Rotation"],
  ["consensus", "운용사 컨센서스", "Consensus Tracker"], ["stock", "종목 추적", "Stock Intelligence"],
  ["manager", "운용사·운용역", "Manager Tracker"], ["performance", "ETF 성과", "ETF Performance"],
  ["backtest", "신호 검증", "Signal Backtest"],
];
const horizons = [1, 5, 20, 60];
const kinds = { entry: "신규 편입", exit: "편출", increase: "수량 증가", decrease: "수량 감소" };
const choices = { view: "daily", code: "", manager: "", issuer: "", sectorDate: "", consensus: "공통 조정", aumAscending: false };
const NA = "—";
const fmt = value => valid(value) ? format(value, 2) : NA;
const pct = value => valid(value) ? etfPercent(value) : NA;
const signed = (value, unit = "") => valid(value) ? (value > 0 ? "+" : "") + fmt(value) + unit : NA;
const delta = value => valid(value) ? etfPercent(value, "%p", true) : NA;
const money = value => valid(value) ? fmt(value / 1e8) + "억" : NA;
const tag = (text, value) => create("span", { className: "ei-tag " + (valid(value) ? direction(value) : ""), text });
const note = text => create("p", { className: "ei-note", text });
const message = text => create("p", { className: "ei-empty", text });
const block = (title, subtitle, ...children) => create("section", { className: "ei-block" },
  create("header", { className: "ei-head" }, create("h3", { text: title }), subtitle && note(subtitle)), ...children);
const field = (label, control) => create("label", { className: "ei-field" }, create("span", { text: label }), control);
const option = (value, text) => create("option", { value, text });
const stat = (label, value, detail) => create("div", {}, create("dt", { text: label }), create("dd", { text: value }), detail && create("small", { text: detail }));
const stats = (...items) => create("dl", { className: "ei-stats" }, items);
const duo = (main, sub) => create("span", { className: "ei-duo" }, main, sub && create("small", { text: sub }));
const disc = (label, ...nodes) => create("details", { className: "ei-details" }, create("summary", { text: label }), ...nodes);
const list = values => values?.length ? values.join(" · ") : NA;
const ordered = (a, b) => a.localeCompare(b, "ko");
const byName = (a, b) => ordered(a.name, b.name);
const sum = values => values.length ? values.reduce((a, b) => a + b, 0) : null;
const count = value => Array.isArray(value) ? value.length : value;
const compact = text => String(text ?? "").normalize("NFKC").toLocaleLowerCase("ko").replace(/\s+/g, "");
function matches(term, ...values) {
  return values.some(value => compact(value).includes(compact(term)));
}
const cellText = value => value?.textContent ?? String(value ?? "");
// dropEmpty: 모든 행이 "—"인 열은 정보가 없으므로 빼고, 남은 열 기준으로 옵션 색인을 다시 맞춘다.
function dataTable(label, headers, rows, numeric = [], options = {}) {
  const keep = headers.map((_, i) => i).filter(i => !options.dropEmpty || !rows.length || rows.some(row => cellText(row[i]).trim() !== NA));
  const remap = list => list?.flatMap(i => keep.includes(i) ? [keep.indexOf(i)] : []);
  return table(keep.map(i => headers[i]), rows.map(row => keep.map(i => row[i])), {
    label, numeric: remap(numeric), className: "ei-table" + (options.stack ? " ei-stack" : ""),
    stack: options.stack, wide: remap(options.wide), pair: remap(options.pair), hideMobile: remap(options.hideMobile),
  });
}
function button(text, onClick, className = "ei-link") {
  const node = create("button", { type: "button", className, text });
  node.onclick = onClick;
  return node;
}
function drawStockLink(ctx, code) {
  const name = ctx.stocks[code]?.name || code;
  return duo(button(name, () => ctx.openStock(code)), code);
}
function periodCells(stock) {
  return horizons.map(h => {
    const w = stock.windows?.[h];
    return w && valid(w.net) ? create("span", { className: "ei-net " + direction(w.net),
      title: h + "거래일 · 증가 " + w.inc.length + "곳 · 감소 " + w.dec.length + "곳 · 양방향 " + w.mixed.length + "곳",
      text: signed(w.net) }) : create("span", { className: "ei-unavailable", title: "비교 가능한 공시 부족", text: NA });
  });
}
function coverage(w) {
  return w ? fmt(w.participants) + " / " + fmt(count(w.observed)) + "곳" : NA;
}
function breadthScore(ctx, w) {
  if (!w?.participants || !ctx.trackedActive) return null;
  // Older cached artifacts stored agreement among participants under the same field.
  return ctx.intelligence.coverage.trackedActiveIssuers === ctx.trackedActive ? w.score : 100 * w.net / ctx.trackedActive;
}
function breadthMethod(ctx) {
  return "방향 확산도 = (수량 증가 운용사 수 − 감소 운용사 수) ÷ 추적 액티브 운용사 수 × 100. 현재 분모는 " +
    ctx.trackedActive + "곳입니다. +는 증가 우위, −는 감소 우위입니다. 같은 운용사의 양방향 조정은 상쇄하고, 관측되지 않은 곳의 방향은 추정하지 않습니다.";
}
function since(fund, day) {
  return fund?.history?.findLast(row => row.date === day);
}
function weightNotional(ctx, ticker, change) {
  const amount = since(ctx.capital?.funds?.[ticker], ctx.intelligence?.asOf)?.aumKrw;
  return valid(amount) && valid(change) ? amount * change / 100 : null;
}

function daily(ctx) {
  const { intelligence: data, legacy, stocks } = ctx;
  const signals = data?.signals || [];
  const rows = signals.flatMap(signal => {
    const stock = stocks[signal.code];
    if (!stock) return [];
    const fund = ctx.byTicker.get(signal.ticker);
    const w = stock.windows?.[1];
    const score = breadthScore(ctx,w);
    return [[fmt(signal.priority), drawStockLink(ctx, signal.code),
      duo(signal.reason, [stock.pattern, valid(signal.magnitudePercentile) && "과거 변화폭 " + fmt(signal.magnitudePercentile) + "백분위"].filter(Boolean).join(" · ")),
      duo(delta(signal.changePp), fund?.name || ""), money(weightNotional(ctx, signal.ticker, signal.changePp)),
      w ? duo(tag(signed(score, "점"), score), coverage(w)) : NA,
      ...periodCells(stock)]];
  });
  const title = "오늘 먼저 볼 " + (signals.length ? signals.length + "종목" : "종목");
  const triggered = data?.coverage?.rawChanges;
  const lead = valid(triggered) ? fmt(triggered) + "건의 일별 비중 변화에서 수량 조정과 운용사 간 방향을 확인합니다." :
    "종목별 공시와 운용사 간 수량 조정을 확인합니다.";
  const timeline = disc("선별 기준과 표 읽기",
    note(breadthMethod(ctx)),
    note("순서는 공시를 살펴볼 우선순위입니다. 1·5·20·60일 열은 증가 운용사 수에서 감소 운용사 수를 뺀 값입니다. 비중 환산액은 대표 ETF의 당일 순자산 × 비중 증감(%p) ÷ 100입니다. 주가 변화도 포함될 수 있습니다."),
    data?.method && typeof data.method === "string" ? note(data.method) : null);
  const archive = disc("전체 일별 편입·편출과 필터 보기",
    create("div", { className: "ei-original" }, legacy.overview, legacy.filter, legacy.positive, legacy.negative, legacy.criteria));
  return [block(title, lead, rows.length && ctx.trackedActive ? note("1일 방향 확산도는 액티브 운용사 " + ctx.trackedActive + "곳 기준입니다. 한 곳의 순증가는 +" + fmt(100/ctx.trackedActive) + "점, 순감소는 −" + fmt(100/ctx.trackedActive) + "점입니다.") : null, rows.length ? dataTable("오늘의 우선 검토 종목",
    ["순서","종목","선별 근거","대표 공시 비중 증감","비중 환산액 (억원)","1일 방향 확산도 · 참여/관측","1일","5일","20일","60일"], rows, [0,3,4,5,6,7,8,9],
    { stack: true, dropEmpty: true, wide: [1, 2], pair: [3, 4, 5], hideMobile: [0] }) :
    message(data ? "이 기준일에 선별 조건을 충족한 종목이 없습니다." : "공시에서 계산한 핵심 신호를 불러오는 중이거나 자료가 없습니다."), timeline), archive];
}

function consensus(ctx) {
  const all = Object.entries(ctx.stocks);
  const search = create("input", { type: "search", placeholder: "종목명 또는 코드", "aria-label": "컨센서스 종목 검색" });
  const criteria = ["공통 조정", "지속 증가·축소", "방향 전환", "전체 종목"];
  const filter = create("select", {"aria-label":"방향 필터"}, criteria.map(k => option(k,k)));
  filter.value = choices.consensus;
  const result = create("div");
  let limit = 50;
  function draw() {
    const found = all.filter(([code, stock]) => {
      if (!matches(search.value, code, stock.name)) return false;
      if (filter.value === criteria[0]) return stock.windows?.[1]?.participants >= 2;
      if (filter.value === criteria[1]) return /지속/.test(stock.pattern);
      if (filter.value === criteria[2]) return /전환/.test(stock.pattern);
      return true;
    }).sort((a,b) => (b[1].windows?.[1]?.participants || 0) - (a[1].windows?.[1]?.participants || 0) ||
      Math.abs(b[1].windows?.[1]?.net || 0) - Math.abs(a[1].windows?.[1]?.net || 0) || byName(a[1],b[1]));
    const rows = found.slice(0,limit).map(([code, stock]) => {
      const w = stock.windows?.[1];
      const voters = w ? disc(coverage(w), note("증가 · " + list(w.inc)), note("감소 · " + list(w.dec)), note("양방향 · " + list(w.mixed))) : NA;
      const score = breadthScore(ctx,w);
      return [drawStockLink(ctx,code),stock.pattern || NA,...periodCells(stock),tag(signed(score,"점"),score),voters];
    });
    result.replaceChildren(note(fmt(found.length) + "종목"), rows.length ? dataTable("운용사 조정의 기간별 지속성",
      ["종목","관측 패턴","1일","5일","20일","60일","1일 방향 확산도","참여 / 관측 운용사"], rows, [2,3,4,5,6],
      { stack: true, dropEmpty: true, wide: [0, 1, 7], pair: [6] }) :
      message("조건에 맞는 종목이 없습니다."));
    if (found.length > limit) result.append(button("다음 50종목 보기", () => { limit += 50; draw(); }, "button"));
  }
  search.oninput = () => { limit=50; draw(); };
  filter.onchange = () => { choices.consensus=filter.value; limit=50; draw(); };
  draw();
  return [block("운용사 방향 확산도", "같은 운용사의 여러 ETF는 한 곳으로 집계합니다. 참여 / 관측을 펼치면 종목별 증가·감소 운용사를 볼 수 있습니다.",
    create("div", { className:"ei-controls" },field("종목 검색",search),field("범위",filter)),result,
    note(breadthMethod(ctx))),
    disc("기존 운용사 공통 조정 상세와 ETF 필터 열기",create("div",{className:"ei-original"},ctx.legacy.filter,ctx.legacy.shared))];
}

function sector(ctx) {
  const { capital, intelligence: intel } = ctx;
  const calendar = intel?.sessions || [];
  const dates = new Set();
  for (const f of Object.values(capital?.funds || {})) {
    for (const row of f.history || []) if (row.date <= (intel?.asOf || capital.asOf) && valid(row.aumKrw)) dates.add(row.date);
  }
  const available = [...dates].sort().reverse();
  const picker = create("select", {"aria-label":"산업별 자금 기준일"},available.map(v=>option(v,v)));
  picker.value = available.includes(choices.sectorDate) ? choices.sectorDate : available[0] || "";
  const body = create("div");
  function draw() {
    const day=picker.value;
    const cut = calendar.indexOf(day);
    const groups = new Map();
    for (const f of ctx.funds) {
      const theme=f.sector || "미분류";
      if (!groups.has(theme)) groups.set(theme,[]);
      groups.get(theme).push(f);
    }
    const ranked = [...groups].map(([name,funds]) => {
      const observations = funds.map(f => ctx.capital?.funds?.[f.ticker]?.history || []);
      const values = [1,5,20].map(n => {
        const days=n===1 ? [day] : cut >= n-1 ? calendar.slice(cut-n+1,cut+1) : [];
        if (!days.length) return {value:null,count:0};
        const totals=observations.map(obs => days.map(d => obs.find(row=>row.date===d)?.netCreationKrw))
          .filter(vals=>vals.every(valid)).map(sum);
        return {value:sum(totals),count:totals.length};
      });
      return {name,size:funds.length,values};
    }).sort((a,b)=>(b.values[0].value ?? -Infinity) - (a.values[0].value ?? -Infinity) || ordered(a.name,b.name));
    const latest = ranked.filter(r=>valid(r.values[0].value));
    const themeAssets = [...groups].map(([theme, funds]) => {
      const values = funds.map(fund => since(capital?.funds?.[fund.ticker], day)?.aumKrw).filter(valid);
      return { theme, total:sum(values), count:values.length, tracked:funds.length };
    }).filter(row => row.count).sort((a,b) => b.total-a.total);
    const observedAssets = sum(themeAssets.map(row => row.total));
    const assets = themeAssets.length && block("테마별 ETF 순자산 규모", day + " 같은 날 순자산이 공시된 ETF를 테마별로 합산했습니다. 순자산에는 가격 변동이 포함됩니다.",
      dataTable("테마별 ETF 순자산", ["산업·테마","확인된 순자산 (억원)","확인된 전체 순자산 중 비중","공시 / 추적 ETF"],
        themeAssets.map(r=>[r.theme,money(r.total),pct(observedAssets>0 ? 100*r.total/observedAssets : null),r.count+" / "+r.tracked]),[1,2,3]));
    if (!latest.length) {
      body.replaceChildren(message("이 날짜의 순설정액을 계산할 수 있는 연속 좌수·기준가 공시가 없습니다."), ...(assets ? [assets] : [])); return;
    }
    const max = Math.max(...latest.map(r=>Math.abs(r.values[0].value)),1);
    const rows=ranked.map(r=>[r.name,...r.values.map((v,i)=>{
      const meter=create("i",{className:"ei-bar " + direction(v.value)});
      meter.style.width=Math.abs(v.value || 0)/max*100+"%";
      return create("div",{className:"ei-flow"},duo(money(v.value),v.count+"/"+r.size+"개 ETF"),i===0 && valid(v.value) && meter);
    })]);
    const inflow=latest.find(r=>r.values[0].value>0);
    const outflow=latest.findLast(r=>r.values[0].value<0);
    body.replaceChildren(stats(stat("1일 최대 순설정",inflow?.name || NA,inflow && money(inflow.values[0].value)+" 원"),
      stat("1일 최대 순환매",outflow?.name || NA,outflow && money(outflow.values[0].value)+" 원"),
      stat("당일 금액 확인",latest.reduce((n,row)=>n+row.values[0].count,0)+"개",ctx.funds.length+"개 추적 ETF 중")),
      dataTable("ETF 테마별 순설정 추정액",["ETF 산업·테마","1거래일","5거래일 누적","20거래일 누적"],rows,[1,2,3]), ...(assets ? [assets] : []));
  }
  picker.onchange=()=>{choices.sectorDate=picker.value;draw();};
  draw();
  return [block("산업별 ETF 순설정", "ETF의 산업·테마별 설정·환매 추정액입니다. 종목별 매매와는 집계 범위가 다릅니다.",
    available.length ? field("자금 관측일",picker) : null,body,
    note("금액은 억원 단위입니다. 기간 안의 모든 거래일에 순설정액이 관측된 ETF만 합산합니다. 셀 아래 숫자는 금액이 확보된 상품 수와 추적 상품 수입니다."))];
}

function plot(key, title, subtitle, lines, range) {
  return chartCard({ key, title, subtitle, lines, allowIndexed:false, span:"span-12" },
    { view:{range, bounds:range, indexed:false}, onZoom:()=>{} });
}

function securityCode(ctx, raw) {
  return ctx.intelligence?.securityAliases?.[raw] ?? raw;
}

function positionRows(ctx, code) {
  const positions = [];
  for (const [ticker,fund] of Object.entries(ctx.capital?.funds || {})) {
    if (fund.asOf !== ctx.intelligence?.asOf || !fund.positions) continue;
    const key=Object.keys(fund.positions).find(raw=>securityCode(ctx,raw)===code);
    if (key) positions.push({ticker,...fund.positions[key]});
  }
  return positions;
}

function stockPage(ctx) {
  const stocks=ctx.stocks;
  if (!Object.keys(stocks).length) return [block("종목별 ETF 추적",null,message("종목별 공시 이력을 기다리고 있습니다."))];
  const search=create("input",{type:"search",placeholder:"예: 디케이티 또는 290550","aria-label":"보유 종목 검색"});
  const results=create("div",{className:"ei-search-results"});
  const detail=create("div",{className:"ei-stack"});
  function pick(code) {
    choices.code=code;
    destroyPlots(detail);
    detail.replaceChildren(...stockDetail(ctx,code));
  }
  const all=Object.entries(stocks).sort((a,b)=>byName(a[1],b[1]));
  function suggest() {
    const term=search.value.trim();
    const found=term?all.filter(([code,s])=>matches(term,code,s.name)):[];
    results.replaceChildren();
    if (term) {
      for (const [code,s] of found.slice(0,16)) results.append(button(s.name+" · "+code,()=>{pick(code);search.value="";suggest();},"ei-chip"));
      if (!found.length) results.append(note("보관된 바스켓에서 일치하는 종목을 찾지 못했습니다."));
      if (found.length>16) results.append(note(fmt(found.length)+"개 일치 · 이름이나 코드를 더 입력하세요."));
    }
    search.onkeydown=event=>{
      if (event.key==="Enter" && found.length) { pick(found[0][0]); search.value=""; suggest(); }
    };
  }
  search.oninput=suggest;
  const code=stocks[choices.code] ? choices.code : ctx.intelligence.signals?.[0]?.code || all[0][0];
  pick(code);
  return [create("div",{className:"ei-search"},field("보유 종목 검색",search),results),detail];
}

function stockDetail(ctx,code) {
  const s=ctx.stocks[code], day=ctx.intelligence.asOf;
  const w=s.windows?.[1];
  const events=s.events || [];
  const positions=positionRows(ctx,code);
  const priced=positions.filter(p=>valid(p.estimatedValueKrw) && s.holders.some(h=>h.ticker===p.ticker));
  const exposure=sum(priced.map(p=>p.estimatedValueKrw));
  const prices=ctx.backtest?.stocks?.[code];
  const turnoverDay=prices?.turnoverAsOf;
  const prevSession=ctx.intelligence.sessions.at(-2);
  const turnover=turnoverDay && [day,prevSession].includes(turnoverDay) && prices.averageTurnoverKrw>0 ? prices.averageTurnoverKrw : null;
  const head=block(s.name+" · "+code,day+" 보유 공시",
    stats(stat("수량 증가",w ? w.inc.length+"곳" : NA,list(w?.inc)),stat("수량 감소",w ? w.dec.length+"곳" : NA,list(w?.dec)),
      stat("1일 방향 확산도",signed(breadthScore(ctx,w),"점"),"추적 "+ctx.trackedActive+"곳 · 참여 / 관측 "+coverage(w)),stat("확인된 추정 보유금액",money(exposure),priced.length+"/"+s.holders.length+"개 보유 ETF · 억원")));
  const holderRows=s.holders.map(h=>{
    const fund=ctx.byTicker.get(h.ticker), position=priced.find(p=>p.ticker===h.ticker);
    let changePp=null;
    if (fund?.comparison?.to===day && fund.comparison.from===ctx.intelligence.periods?.[1]?.from) {
      if (valid(h.weight) && fund.previous?.complete && fund.previous.date===fund.comparison.from) {
        const previous=fund.previous.holdings.find(v=>v.assetType==="security" && securityCode(ctx,v.code)===code);
        if (!previous || valid(previous.weightPct)) changePp=h.weight-(previous?.weightPct ?? 0);
      } else {
        const matches=fund.comparison.changes.filter(v=>securityCode(ctx,v.code)===code);
        if (matches.length===1) changePp=matches[0].deltaPp;
      }
    }
    const notional=weightNotional(ctx,h.ticker,changePp);
    return [fund ? holdingsTrigger(fund) : h.ticker,pct(h.weight),delta(changePp),money(notional),
      pct(turnover && valid(notional) ? notional/turnover*100 : null),fmt(h.quantity),fmt(position?.estimatedQuantity),money(position?.estimatedValueKrw)];
  });
  const holders=block("ETF별 보유 비중","비중 환산 증감은 기준일 ETF의 AUM × 비중 변화입니다. 가격 변동이 포함된 규모 비교치입니다.",
    holderRows.length?dataTable("종목별 현재 보유 공시",
    ["ETF · 운용사","보유 비중","1일 비중 증감","비중 환산 증감 (억원)","환산액 / 20일 거래대금","CU당 수량","전체 추정 수량","추정 보유액 (억원)"],holderRows,[1,2,3,4,5,6,7]):
    message("기준일의 보유 ETF가 없습니다. 과거 공시 이력은 아래에서 확인할 수 있습니다."));
  if (turnover) holders.append(note("거래대금 분모 · "+turnoverDay+"까지 최근 20거래일 일평균 "+money(turnover)+"원"));
  const capitalRows=positions.filter(p=>[p.quantityDelta,p.allocationQuantityDelta,p.creationQuantityDelta].some(valid)).map(p=>[
    ctx.byTicker.get(p.ticker)?.name || p.ticker,fmt(p.quantityDelta),fmt(p.allocationQuantityDelta),fmt(p.creationQuantityDelta),
    money(p.allocationValueKrw),money(p.creationValueKrw),
    pct(turnover && valid(p.allocationValueKrw) ? p.allocationValueKrw/turnover*100 : null),
    pct(turnover && valid(p.creationValueKrw) ? p.creationValueKrw/turnover*100 : null),
  ]);
  const allocation=block("수량 변화의 두 원인","ETF별 전체 추정 수량 변화를 바스켓 조정과 설정·환매로 분해합니다.",
    capitalRows.length ? dataTable("ETF별 수량 분해",["ETF","전체 수량 증감","조정 수량","설정·환매 수량","조정액 (억원)","설정액 (억원)","조정액 / 거래대금","설정액 / 거래대금"],capitalRows,[1,2,3,4,5,6,7]) :
    message("같은 날짜의 좌수·CU 크기와 연속된 구성내역이 확보되면 종목별 수량 분해를 표시합니다."),
    note("바스켓이 보유자산을 대표한다는 가정의 추정치입니다. 유통주식 수·유통시가총액 대비 비율은 검증된 원천이 필요합니다."),
    turnover && note("거래대금 기준 · "+turnoverDay+"까지 20거래일 일평균 "+money(turnover)+"원"),
    turnover && prices?.sourceUrl && sourceLink("거래대금 원천",prices.sourceUrl));
  const trendRange={from:ctx.intelligence.sessions[0],to:day};
  const trend=(s.trend || []).map(p=>({date:p.date,value:p.observed>0 ? p.inc-p.dec : null}));
  const series=plot("etf-stock-issuer-trend","일별 순증 운용사","액티브 ETF 기준 · 증가 운용사 수 − 감소 운용사 수 · "+trendRange.from+" ~ "+day,
    [{id:"net",label:"순증 운용사",unit:"곳",points:trend}],trendRange);
  const historic=[...events].sort((a,b)=>b.date.localeCompare(a.date)||Math.abs(b.deltaPp||0)-Math.abs(a.deltaPp||0));
  const filter=create("select",{"aria-label":"종목 이력 유형"},option("all","전체 수량 조정"),option("entryExit","신규 편입·편출"),option("increase","수량 증가"),option("decrease","수량 감소"));
  const rowsArea=create("div");
  let visible=30;
  function history() {
    const selected=historic.filter(e=>filter.value==="all" || (filter.value==="entryExit" ? ["entry","exit"].includes(e.kind) : e.kind===filter.value));
    const rows=selected.slice(0,visible).map(e=>[e.date,ctx.byTicker.get(e.ticker)?.name || e.ticker,kinds[e.kind] || e.kind,
      signed(e.quantityChange),pct(e.previousWeight)+" → "+pct(e.newWeight),delta(e.deltaPp)]);
    rowsArea.replaceChildren(note(fmt(selected.length)+"건 · 최근 거래일 순"), rows.length?dataTable("종목별 수량 조정 이력",
      ["거래일","ETF","구분","CU당 수량 증감","비중 변화","변화폭"],rows,[3,4,5]):message("해당 유형의 공시가 없습니다."));
    if (selected.length>visible) rowsArea.append(button("다음 30건 보기",()=>{visible+=30;history();},"button"));
  }
  filter.onchange=()=>{visible=30;history();}; history();
  const timeline=block("편입·편출 및 수량 조정 이력",null,field("유형",filter),rowsArea);
  return [head,holders,series,stockPrices(ctx,s,prices,trendRange),allocation,timeline];
}

function stockPrices(ctx,stock,prices,range) {
  const available=[...new Set([...stock.holders.map(h=>h.ticker),...stock.events.map(e=>e.ticker)])];
  const picker=create("select",{"aria-label":"수량 비교 ETF"},available.map(t=>option(t,ctx.byTicker.get(t)?.name || t)));
  const area=create("div");
  const source=prices?.sourceUrl && sourceLink("한국주식데이터 · 원천 금융위원회 공공데이터포털",prices.sourceUrl);
  function chart() {
    destroyPlots(area);
    const q=new Map();
    for (const e of stock.events) if(e.ticker===picker.value) {
      if(valid(e.previousQuantity)) q.set(e.from,e.previousQuantity);
      if(valid(e.newQuantity)) q.set(e.date,e.newQuantity);
    }
    const latest=stock.holders.find(h=>h.ticker===picker.value);
    if(valid(latest?.quantity)) q.set(range.to,latest.quantity);
    const history=(prices?.priceIndex || []).filter(p=>valid(p.value) && p.date>=range.from && p.date<=range.to);
    const first=history.find(p=>p.value>0 && q.get(p.date)>0);
    if (!history.length) {
      area.replaceChildren(message("이 종목의 검증된 종가 자료가 없어 가격 비교를 표시할 수 없습니다.")); return;
    }
    if (!first) {
      area.replaceChildren(plot("etf-stock-price","종가 지수","같은 날의 양수 수량 공시가 없어 두 계열의 공통 기준점을 정할 수 없습니다.",
        [{id:"price",label:"종가 지수",unit:"pt",points:history}],range)); return;
    }
    // Keep only actually observed paired dates: missing CU disclosures never imply a zero holding.
    const pairs=history.filter(p=>p.date>=first.date && valid(q.get(p.date)));
    const price=pairs.map(p=>({date:p.date,value:100*p.value/first.value}));
    const quantity=pairs.map(p=>({date:p.date,value:100*q.get(p.date)/q.get(first.date)}));
    area.replaceChildren(plot("etf-stock-price-cu","종가와 CU당 보유수량",first.date+" = 100 · 두 수치가 함께 확인된 "+pairs.length+"일",
      [{id:"price",label:"종가",unit:"지수",points:price},{id:"cu",label:"CU당 수량",unit:"지수",points:quantity}],range));
  }
  picker.onchange=chart; chart();
  return block("주가·보유수량 비교","ETF별 공시 수량은 설정단위가 다르므로 한 상품씩 비교합니다.",
    available.length?field("비교 ETF",picker):null,area,source);
}

function manager(ctx) {
  const records=ctx.managers?.funds || {};
  const issuers=[...new Set(ctx.funds.map(f=>f.issuer))].sort(ordered);
  const select=create("select",{ "aria-label":"추적 운용사" },option("","전체 운용사 ("+issuers.length+"곳)"),issuers.map(i=>option(i,i)));
  select.value=issuers.includes(choices.issuer)?choices.issuer:"";
  const person=create("select",{"aria-label":"운용인력"});
  const result=create("div");
  function people() {
    person.replaceChildren(option("","전체 운용인력"));
    let total=0;
    for (const issuer of issuers.filter(i=>!select.value || i===select.value)) {
      const roles=ctx.funds.filter(f=>f.issuer===issuer).flatMap(f=>[...(records[f.ticker]?.lead||[]),...(records[f.ticker]?.deputy||[])]);
      const names=[...new Set(roles)].sort(ordered);
      total+=names.length;
      if (names.length) person.append(create("optgroup",{label:issuer},names.map(name=>option(JSON.stringify([issuer,name]),name))));
    }
    person.options[0].textContent="전체 운용인력 ("+total+"명)";
    person.value=[...person.options].some(o=>o.value===choices.manager)?choices.manager:"";
    draw();
  }
  function draw() {
    const [employer, name]=person.value?JSON.parse(person.value):[];
    const funds=ctx.funds.filter(f=>{
      const r=records[f.ticker];
      return (!select.value || f.issuer===select.value) &&
        (!person.value || (f.issuer===employer && [...(r?.lead||[]),...(r?.deputy||[])].includes(name)));
    });
    const day=ctx.intelligence?.asOf;
    const active=funds.filter(f=>f.latest?.date===day && f.latest?.complete);
    const compares=active.filter(f=>f.comparison?.to===day && f.comparison?.from===ctx.intelligence?.periods?.[1]?.from);
    const moves=compares.flatMap(f=>f.comparison.changes).filter(c=>valid(c.quantityChange) && c.quantityChange!==0);
    const positions=active.map(f=>{
      const holdings=f.latest.holdings.filter(h=>h.assetType==="security" && valid(h.weightPct)).sort((a,b)=>b.weightPct-a.weightPct);
      const top=holdings.slice(0,5);
      return [holdingsTrigger(f),f.sector,top.length===5?pct(sum(top.map(h=>h.weightPct))):NA,
        create("span",{},holdings.slice(0,3).flatMap((h,i)=>{
          const code=securityCode(ctx,h.code);
          return [i>0?" · ":"",ctx.stocks[code]?button(h.name,()=>ctx.openStock(code)):h.name];
        }))];
    });
    const names=(roles,label)=>roles?.length?roles.join(" · "):Array.isArray(roles)?"미지정":label;
    const rows=funds.map(f=>{
      const r=records[f.ticker];
      return [holdingsTrigger(f),f.issuer,names(r?.lead,"미확인"),names(r?.deputy,"미확인"),r?.asOf||NA,
        r?duo(sourceLink("공시 원문",r.url),ctx.managers?.unconfirmed?.includes(f.ticker)?"재확인 대기":null):NA];
    });
    result.replaceChildren(stats(stat("대상 ETF",funds.length+"개",select.value || "전체 운용사"),
      stat("수량 증가 공시",moves.filter(c=>c.quantityChange>0).length+"건",compares.length+"개 ETF 비교"),
      stat("수량 감소 공시",moves.filter(c=>c.quantityChange<0).length+"건",day || "기준일 대기")),
      dataTable("운용사 및 운용역별 상품",["ETF","운용사","책임운용역","부책임운용역","공시 기준일","출처"],rows),
      create("h4",{text:"포트폴리오 집중도"}),
      positions.length?dataTable("상품별 운용 집중도",["ETF","산업·테마","상위 5종목 비중","상위 보유종목"],positions,[2]):message("기준일의 전체 보유 공시가 없습니다."));
  }
  select.onchange=()=>{choices.issuer=select.value;choices.manager="";people();};
  person.onchange=()=>{choices.manager=person.value;draw();};
  people();
  return [block("운용사·운용역별 포트폴리오","선택한 운용역이 공시에 등재된 ETF의 집중도와 수량 조정을 비교합니다. 수량 조정의 집계 단위는 ETF·종목입니다.",
    create("div",{className:"ei-controls"},field("운용사",select),field("운용역",person)),result)];
}

function performance(ctx) {
  const funds=[...ctx.funds].sort(byName);
  const amounts=funds.map(f=>{
    const cap=ctx.capital?.funds?.[f.ticker];
    return since(cap,cap?.asOf)?.aumKrw;
  });
  const rows=funds.map(f=>{
    const cap=ctx.capital?.funds?.[f.ticker];
    const r=since(cap,cap?.asOf), b=cap?.benchmark;
    const units=valid(r?.listedUnits)?fmt(r.listedUnits):valid(r?.impliedUnits)?duo(fmt(r.impliedUnits),"순자산·NAV 역산"):NA;
    const bench=b && valid(b.fundPct) && valid(b.benchmarkPct) && valid(b.excessPct);
    return [holdingsTrigger(f),cap?.asOf||NA,money(r?.aumKrw),units,fmt(r?.cuSize),money(r?.netCreationKrw),
      bench?duo(b.name,b.from+" ~ "+b.to):NA,bench?pct(b.fundPct):NA,bench?pct(b.benchmarkPct):NA,bench?delta(b.excessPct):NA,
      cap?.sourceUrl?sourceLink("공시 원문",cap.sourceUrl):NA];
  });
  const grid=dataTable("상품별 AUM과 벤치마크",["ETF","자본 관측일","AUM (억원)","상장좌수","1CU 좌수","순설정 추정 (억원)","지수 · 비교 기간","ETF","벤치마크","초과 성과","출처"],rows,[2,3,4,5,7,8,9]);
  const header=grid.querySelector("thead tr").cells[2];
  const body=grid.querySelector("tbody");
  const entries=[...body.rows].map((row,i)=>({row, amount:amounts[i], fund:funds[i]}));
  const toggle=button("",()=>{choices.aumAscending=!choices.aumAscending; sortRows();});
  header.replaceChildren(toggle);
  function sortRows() {
    const asc=choices.aumAscending;
    header.setAttribute("aria-sort",asc?"ascending":"descending");
    toggle.textContent="AUM (억원) "+(asc?"↑":"↓");
    toggle.setAttribute("aria-label","AUM "+(asc?"내림차순":"오름차순")+" 정렬");
    entries.sort((a,b)=>{
      if (valid(a.amount) && valid(b.amount)) return (asc?a.amount-b.amount:b.amount-a.amount) || byName(a.fund,b.fund);
      return Number(valid(b.amount))-Number(valid(a.amount)) || byName(a.fund,b.fund);
    });
    body.replaceChildren(...entries.map(e=>e.row));
  }
  sortRows();
  return [ctx.legacy.performance,block("순자산·설정액과 벤치마크",
    "상장좌수, CU 크기와 기준가를 관측일별로 대조합니다. 벤치마크는 같은 기간의 상품 지정 지수와 NAV 등락률로 비교합니다.",
    grid)];
}

function backtest(ctx) {
  const data=ctx.backtest;
  const rows=(data?.rows||[]).map(r=>[
    r.kind==="new"?"신규 편입":r.kind==="exit"?"편출":r.kind,fmt(r.horizon)+"일",fmt(r.n),Array.isArray(r.dates)?fmt(r.dates.length):fmt(r.dates),
    pct(r.meanPct),pct(r.medianPct),pct(r.upPct),duo(delta(r.excessPct),valid(r.benchmarkN) ? r.benchmarkN+"건 비교" : null),
  ]);
  const excluded=data?.excluded;
  return [block("편입·편출 이후 수익률","공시를 확인할 수 있었던 시점 이후 국내 종목의 가격 변화와 같은 기간 시장 수익률을 비교합니다.",
    rows.length?dataTable("신호 이후 실제 수익률",["관측 신호","보유 거래일","표본","신호일 수","평균","중앙값","상승 비율","시장 대비 평균"],rows,[1,2,3,4,5,6,7]):
      message("공시 시각과 이후 종가가 함께 검증된 표본을 기다리고 있습니다."),
    data?.method && note(data.method),data?.priceAsOf && note("가격 기준일 "+data.priceAsOf+" · 표본의 상승 비율은 과거 관측 결과입니다."),
    excluded && disc("평가 제외 사유",note("공시가 늦었거나 시각 미확인 "+fmt(excluded.lateOrUnknownEvents)+"건 · 국내 가격 미매칭 또는 해외 종목 "+
      fmt(excluded.foreignOrUnmatchedEvents)+"건 · 수익률 측정기간 미경과 "+fmt(excluded.immatureWindows)+"구간 · 가격 누락·정지 등 "+fmt(excluded.missingOrSuspendedWindows)+"구간")),
    data?.sourceUrl && sourceLink("가격 출처 · 한국주식데이터 / 원천 금융위원회 공공데이터포털",data.sourceUrl))];
}

export function renderIntelligence({intelligence,capital,managers,backtest:study,funds=[],legacy={}}) {
  const shell=create("div",{className:"ei-dashboard span-12"});
  const nav=create("nav",{className:"ei-nav","aria-label":"ETF 분석 메뉴"});
  const area=create("div",{className:"ei-content"});
  const stocks=intelligence?.stocks || {};
  const c=intelligence?.coverage || {};
  const groups=Object.values(stocks).filter(s=>s.windows?.[1]?.participants>=2).length;
  const mast=create("section",{className:"ei-mast"},
    create("div",{className:"ei-brand"},create("h2",{text:"ETF Intelligence Dashboard"}),
      create("span",{className:"ei-asof",text:intelligence?.asOf ? "공시 기준 "+intelligence.asOf : "공시 기준일 확인 중"})),
    stats(stat("추적 ETF",fmt(c.trackedFunds ?? funds.length)+"개"),stat("운용사",fmt(c.trackedIssuers ?? new Set(funds.map(f=>f.issuer)).size)+"곳"),
      stat("일별 비교 가능",fmt(c.comparableFunds)+"개"),stat("공통 수량 조정",intelligence?fmt(groups)+"종목":NA)));
  const ctx={intelligence,capital,managers,backtest:study,funds,legacy,stocks,byTicker:new Map(funds.map(f=>[f.ticker,f])),
    trackedActive:c.trackedActiveIssuers ?? new Set(funds.filter(f=>f.strategy==="액티브").map(f=>f.issuer)).size,
    openStock(code) {
      choices.code=code;
      show("stock");
      nav.scrollIntoView({block:"nearest"});
      nav.querySelector('[aria-current="page"]')?.focus({preventScroll:true});
    }};
  const render={daily,sector,consensus,stock:stockPage,manager,performance,backtest};
  function show(key) {
    choices.view=key;
    for(const b of nav.children) {
      const active=b.dataset.view===key;
      if(active) b.setAttribute("aria-current","page"); else b.removeAttribute("aria-current");
    }
    destroyPlots(area);
    area.replaceChildren(...render[key](ctx).filter(Boolean));
  }
  for (const [key,label,en] of views) {
    const b=create("button",{type:"button","data-view":key},create("strong",{text:label}),create("small",{text:en}));
    b.onclick=()=>show(key); nav.append(b);
  }
  shell.append(mast,nav,area); show(choices.view);
  return [shell];
}
