import { create, sourceLink, table } from "./dom.mjs";

const base = "https://aikstockdata.com/data/public/";
const periods = [20, 60, 120, 200];
const downloaded = new Map();
const personal = new Map();
const iso = s => /^\d{4}-\d\d-\d\d$/.test(s) && Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10) === s;

function csvLine(line) {
  const fields = [], pattern = /(?:^|,)("(?:[^"]|"")*"|[^",]*)(?=,|$)/gy;
  let position = 0;
  while (position < line.length) {
    pattern.lastIndex = position;
    const match = pattern.exec(line);
    if (!match || pattern.lastIndex <= position) throw Error("CSV 열 구분을 확인해 주세요.");
    fields.push(match[1].startsWith('"') ? match[1].slice(1,-1).replace(/""/g, '"') : match[1]);
    position = pattern.lastIndex;
  }
  return fields;
}

function integer(value) {
  if (typeof value !== "string" || !/^-?\d+$/.test(value)) return null;
  const number = Number(value);
  return Number.isSafeInteger(number) ? number : null;
}

function dateKey(value) {
  if (typeof value !== "string" || !/^\d{8}$/.test(value)) throw Error("시세 기준일이 올바르지 않습니다.");
  const day = value.slice(0,4) + "-" + value.slice(4,6) + "-" + value.slice(6);
  if (!iso(day)) throw Error("시세 기준일이 올바르지 않습니다.");
  return day;
}

export function parseBreadthCsv(raw, expected) {
  const lines = raw.trim().replace(/^\uFEFF/, "").split(/\r?\n/);
  const header = csvLine(lines.shift() || "");
  const cols = ["basDt","종목코드","mrktCtg","clpr","vs","trqu","lstgStCnt"].map(k => header.indexOf(k));
  if (cols.includes(-1) || new Set(header).size !== header.length) throw Error("일별 전종목 시세 CSV의 열을 확인해 주세요.");
  let day;
  const rows = new Map(), markets = new Set();
  for (const line of lines) {
    const fields = csvLine(line);
    if (fields.length !== header.length) throw Error("CSV 행에 누락된 열이 있습니다.");
    const [stamp, code, market, close, diff, volume, shares] = cols.map(i => fields[i]);
    if (!day) day = dateKey(stamp);
    if (stamp !== day.replaceAll("-", "") || (expected && day !== expected)) throw Error("파일 안의 관측일이 일치하지 않습니다.");
    if (!["KOSPI", "KOSDAQ"].includes(market)) continue;
    if (!/^[0-9A-Z]{6}$/.test(code) || rows.has(code)) throw Error("종목코드가 비어 있거나 중복됐습니다.");
    rows.set(code, [market, integer(close), integer(diff), integer(volume), integer(shares)]);
    markets.add(market);
  }
  if (markets.size !== 2) throw Error("두 시장의 종목이 모두 담긴 일별 파일이 필요합니다.");
  return {day, rows};
}

export function calculateBreadth(sessions, files) {
  const results = [];
  let state = new Map(), consecutive = 0;
  for (const day of [...new Set(sessions)].filter(iso).sort()) {
    const current = files.get(day);
    if (!current) { state.clear(); consecutive = 0; continue; }
    consecutive++;
    const following = new Map(), above = [0,0,0,0], eligible = [0,0,0,0];
    for (const [code, [market, close, diff, volume, shares]] of current.rows) {
      if (!(close > 0 && volume > 0 && shares > 0)) continue;
      let prior = state.get(code);
      // A new listing, hiatus, changed reference close/share count or market transfer starts a fresh window.
      if (!prior || prior.market !== market || prior.shares !== shares || diff === null || close - diff !== prior.close) {
        prior = {market, shares, close, values: [], total: [0,0,0,0]};
      }
      prior.close = close;
      const values = prior.values;
      for (const [i,w] of periods.entries()) {
        const dropping = values.length >= w ? values[values.length-w] : 0;
        prior.total[i] += close - dropping;
        if (values.length+1 >= w) {
          eligible[i]++;
          if (close*w > prior.total[i]) above[i]++;
        }
      }
      if (values.length === 200) values.shift();
      values.push(close);
      following.set(code, prior);
    }
    state = following;
    results.push({day, covered: current.rows.size,
      windows: periods.map((w,i) => ({window:w, ready:consecutive >= w, above:above[i], eligible:eligible[i], pct:eligible[i] ? 100*above[i]/eligible[i] : null}))});
  }
  return results;
}

async function fetchChecked(url) {
  const response = await fetch(url, {credentials:"omit", referrerPolicy:"no-referrer", signal:AbortSignal.timeout(25000)});
  if (!response.ok) throw Error("시세 원천 조회에 실패했습니다 (HTTP " + response.status + ").");
  return response;
}

let publicRead;
function readPublic(sessions, report) {
  if (publicRead) return publicRead;
  publicRead = (async () => {
    const catalog = await (await fetchChecked(base + "index.json")).json();
    const listed = catalog?.daily_archive?.quotes_available_dates;
    if (!Array.isArray(listed) || !listed.length) throw Error("공개 시세 목록을 확인하지 못했습니다.");
    const days = [...new Set(listed.map(dateKey))].filter(day => sessions.has(day)).sort().slice(-30);
    if (!days.length) throw Error("확인된 국내 거래일과 공개 파일 날짜가 겹치지 않습니다.");
    const remaining = days.filter(day => !downloaded.has(day));
    let count = days.length - remaining.length;
    report(count, days.length);
    async function worker() {
      for (let day; (day = remaining.shift());) {
        const r = await fetchChecked(base + "daily/quotes_" + day.replaceAll("-", "") + ".csv");
        downloaded.set(day, parseBreadthCsv(await r.text(), day));
        report(++count, days.length);
      }
    }
    const finished = await Promise.allSettled([worker(), worker(), worker()]);
    const failed = finished.find(x => x.status === "rejected");
    if (failed) throw failed.reason;
  })().finally(() => { publicRead = undefined; });
  return publicRead;
}

const fmt = value => value.toLocaleString("ko-KR");
const percent = value => value === null ? "이력 부족" : value.toFixed(1) + "%";

let lastPublication, publicationRead;
function publishedAverages(version) {
  if (!publicationRead || lastPublication !== version) {
    lastPublication = version;
    const url = new URL("../data/breadth-averages.json", import.meta.url);
    if (version) url.searchParams.set("v", version);
    publicationRead = fetch(url, {cache:"no-cache"})
      .then(async response => {
        if (!response.ok) throw Error();
        const data = await response.json();
        if (data.schemaVersion !== 1 || !data.rows?.length || data.asOf !== data.rows.at(-1).day) throw Error();
        return data.rows;
      }).catch(() => { if (lastPublication === version) publicationRead = null; return []; });
  }
  return publicationRead;
}

export function marketAveragePanel(sessionDates, version) {
  const sessions = new Set(sessionDates);
  let published = [];
  const report = create("p", {className:"meta", role:"status", "aria-live":"polite"});
  const latest = create("div"), history = create("div");
  const button = create("button", {type:"button", className:"button", text:"공개 종가로 계산"});
  const picker = create("input", {type:"file", multiple:true, accept:".csv,text/csv", hidden:true});
  const openFiles = create("button", {type:"button", className:"button", text:"내 일별 CSV 추가"});
  openFiles.onclick = () => picker.click();
  function draw() {
    const combined = new Map(published.map(row => [row.day, row]));
    for (const row of calculateBreadth(sessions, new Map([...downloaded, ...personal]))) {
      const existing = combined.get(row.day);
      if (existing) row.windows = row.windows.map((w,i) => !w.ready && existing.windows[i].ready ? existing.windows[i] : w);
      combined.set(row.day, row);
    }
    const rows = [...combined.values()].sort((a,b) => a.day.localeCompare(b.day));
    const recent = rows.at(-1);
    if (!recent) return;
    report.textContent = recent.day + " 종가 · 두 시장 시세 " + fmt(recent.covered) + "종목 · " + fmt(rows.length) + "거래일";
    latest.replaceChildren(table(["기간", "이동평균 상회", "상회 / 비교 가능 종목", "비교 제외"], recent.windows.map(w => [
      w.window + "거래일", w.ready && !w.eligible ? "비교 대상 없음" : percent(w.pct),
      w.ready ? fmt(w.above) + " / " + fmt(w.eligible) : "—", w.ready ? fmt(recent.covered-w.eligible) : "—",
    ]), {numeric:[1,2,3],label:"종가 이동평균 상회 종목 비율"}));
    const observed = rows.filter(r => r.windows.some(w => w.eligible));
    history.replaceChildren(...(observed.length ? [create("details", {}, create("summary", {text:"거래일별 상회 비율 · " + observed.length + "일"}),
      table(["관측일", ...periods.map(w => w + "일선")], [...observed].reverse().map(r => [r.day, ...r.windows.map(w => percent(w.pct))]),
        {numeric:[1,2,3,4], label:"거래일별 이동평균 상회 비율"}))] : []));
  }
  async function work(read) {
    button.disabled = openFiles.disabled = true;
    try { await read(); draw(); }
    catch (e) { report.textContent = "계산을 완료하지 못했습니다. " + (e?.message || "파일과 네트워크 연결을 확인해 주세요."); }
    finally { button.disabled = openFiles.disabled = false; }
  }
  button.onclick = () => work(() => readPublic(sessions, (n,t) => { report.textContent = "일별 시세 읽는 중 · " + n + " / " + t; }));
  picker.onchange = () => work(async () => {
    const added = new Map();
    for (const file of picker.files) {
      const parsed = parseBreadthCsv(await file.text());
      if (!sessions.has(parsed.day) || added.has(parsed.day)) throw Error("등록되지 않은 거래일 또는 중복 파일입니다.");
      added.set(parsed.day, parsed);
    }
    for (const [day, parsed] of added) personal.set(day, parsed);
    picker.value = "";
  });
  report.textContent = "공개 종가 집계를 불러오는 중입니다.";
  publishedAverages(version).then(rows => {
    published = rows;
    if (!rows.length && !downloaded.size && !personal.size) report.textContent = "공개 집계를 읽지 못했습니다. 공개 종가로 다시 계산할 수 있습니다.";
    draw();
  });
  return create("article", {className:"card card-pad span-12"},
    create("h3", {text:"이동평균선 위에 있는 종목 비율"}),
    create("p", {text:"매시간 공개 종가를 확인해 코스피·코스닥 이동평균 상회 비율을 계산합니다. 각 기간에 필요한 연속 거래일이 확보되면 표시됩니다. 보유한 일별 CSV도 추가할 수 있습니다."}),
    create("div", {className:"action-row"}, button, openFiles, picker), report, latest, history,
    create("details", {}, create("summary", {text:"계산 대상과 CSV 형식"}),
      create("p", {text:"당일을 포함한 연속 거래일에 체결된 종목만 비교합니다. 거래 누락·시장 변경·상장주식수 변화 또는 공표 전일비와 실제 종가 차이가 어긋나면 그 거래일부터 다시 셉니다. 비중의 분모는 각 기간의 비교 가능 종목 수이며, 같은 종가는 상회에서 제외합니다. 배당까지 반영한 수정주가와 결과가 다를 수 있습니다."}),
      create("p", {text:"거래일마다 전종목 CSV 한 개를 선택하세요. 필요 열은 basDt, 종목코드, mrktCtg, clpr, vs, trqu, lstgStCnt입니다. 기준일·코드를 대조하며 읽은 자료는 이 탭의 메모리에서만 사용합니다."})),
    create("p", {className:"meta"}, "자료: 한국주식데이터 · 원천 금융위원회 공공데이터포털. ",
      sourceLink("원본 다운로드", "https://aikstockdata.com/downloads"), " · ",
      sourceLink("자료 이용조건", "https://aikstockdata.com/licenses/aiksd-public-1.1.txt")));
}
