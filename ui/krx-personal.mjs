import { create, koreaDate, quantity, sourceLink, table } from "./dom.mjs";

const optionFields = ["call_oi", "put_oi", "call_volume", "put_volume"];
const futureFields = ["futures_oi", "futures_volume"];
const columns = ["date", "product", "scope", "session", ...optionFields, ...futureFields, "oi_date", "oi_timing", "source_url"];
const products = { KOSPI200_OPTIONS: "코스피 200 옵션", KOSPI200_FUTURES: "코스피 200 선물" };
const sessions = { regular: "정규장", night: "야간장", combined: "정규·야간 합산", unspecified: "세션 미표기" };
const timings = { "reported-unspecified": "측정 시점 미표기", "end-of-session": "장 종료", "prior-session": "직전 세션" };
const limit = 8 * 1024 * 1024;

function cells(line) {
  const pattern = /("(?:[^"]|"")*"|[^",]*)(,|$)/gy;
  const row = [];
  for (;;) {
    const match = pattern.exec(line);
    if (!match) throw Error("CSV의 쉼표와 따옴표를 확인해 주세요.");
    const value = match[1];
    row.push((value.startsWith('"') ? value.slice(1, -1).replaceAll('""', '"') : value).trim());
    if (!match[2]) return row;
  }
}

function dateIsValid(day) {
  const parsed = Date.parse(day);
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === day;
}

export function parseLocalKrx(text, today = koreaDate()) {
  const lines = text.replace(/^\uFEFF/, "").trimEnd().split(/\r?\n/);
  const keys = cells(lines.shift());
  if (keys.length !== columns.length || !columns.every(k => keys.includes(k))) throw Error("krx-expiry.csv의 열 구성이 필요합니다.");
  const groups = new Map();
  for (const [i, line] of lines.entries()) {
    if (!line.trim()) continue;
    const fields = cells(line);
    const item = Object.fromEntries(keys.map((key, n) => [key, fields[n]]));
    const problem = () => Error((i + 2) + "행의 날짜·상품·세션·계약 수를 확인해 주세요.");
    if (fields.length !== keys.length || !Object.hasOwn(products, item.product) || !Object.hasOwn(sessions, item.session) ||
        !item.scope || item.scope.length > 160 || !dateIsValid(item.date) || item.date > today) throw problem();
    const timing = item.oi_timing || "reported-unspecified";
    if (!Object.hasOwn(timings, timing) || (item.oi_date && (!dateIsValid(item.oi_date) || item.oi_date > item.date ||
        (timing === "prior-session" && item.oi_date >= item.date) || (timing === "end-of-session" && item.oi_date !== item.date)))) throw problem();
    const selected = item.product === "KOSPI200_OPTIONS" ? optionFields : futureFields;
    const row = { date: item.date, oiDate: item.oi_date, timing };
    for (const key of [...optionFields, ...futureFields]) {
      const value = item[key];
      if (/^(?:null|-|)$/i.test(value)) { row[key] = null; continue; }
      if (!selected.includes(key) || !/^(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(value)) throw problem();
      row[key] = Number(value.replaceAll(",", ""));
      if (!Number.isSafeInteger(row[key])) throw problem();
    }
    const id = JSON.stringify([item.product, item.session, item.scope]);
    if (!groups.has(id)) groups.set(id, { id, product: item.product, session: item.session, scope: item.scope, byDate: new Map() });
    const group = groups.get(id);
    if (group.byDate.has(item.date)) throw Error((i + 2) + "행의 거래일·상품·세션·범위가 중복됩니다.");
    group.byDate.set(item.date, row);
  }
  if (!groups.size) throw Error("파일에 국내 선물·옵션 관측 행이 없습니다.");
  return [...groups.values()].map(({ byDate, ...group }) => ({
    ...group, rows: [...byDate.values()].sort((a, b) => b.date.localeCompare(a.date)),
  }));
}

// Only the current tab holds the parsed private observations. Drop the file reference after reading.
let groups = [], selectedId = "", page = 0, generation = 0, lastError = "", redraw;
export function renderPersonalKrx() {
  const file = create("input", { type: "file", accept: ".csv,text/csv", "aria-label": "개인 KRX CSV 선택" });
  const clear = create("button", { type: "button", className: "button", text: "개인 자료 지우기" });
  const note = create("p", { className: "meta", role: "status" });
  const body = create("div");
  const card = create("article", { className: "card card-pad span-12" },
    create("h3", { text: "개인 KRX 일별 선물·옵션" }),
    create("p", { className: "meta", text: "개인 수집 파일 krx-expiry.csv를 이 탭 안에서 열어 거래일·장 구분별로 조회합니다. 새 파일을 열면 자료가 교체되고 탭을 닫거나 새로고침하면 지워집니다." }),
    create("div", { className: "action-row" }, file, clear), note, body);
  file.onchange = async () => {
    const candidate = file.files?.[0];
    if (!candidate) return;
    const current = ++generation;
    file.value = "";
    try {
      if (candidate.size > limit) throw Error("8 MiB 이하의 CSV 파일을 선택해 주세요.");
      const parsed = parseLocalKrx(await candidate.text());
      if (current !== generation) return;
      groups = parsed;
      page = 0;
      lastError = "";
    } catch (error) {
      if (current !== generation) return;
      lastError = error instanceof Error && error.name === "Error" ? error.message : "CSV를 열지 못했습니다.";
    }
    redraw();
  };
  clear.onclick = () => { generation++; groups = []; selectedId = ""; page = 0; lastError = ""; redraw(); };
  redraw = () => {
    clear.hidden = !groups.length;
    note.textContent = lastError;
    body.replaceChildren();
    if (!groups.length) return;
    const group = groups.find(g => g.id === selectedId) || groups[0];
    selectedId = group.id;
    const selector = create("select", { "aria-label": "개인 KRX 상품·세션·범위" },
      groups.map(g => create("option", { value: g.id, text: [products[g.product], sessions[g.session], g.scope].join(" · ") })));
    selector.value = selectedId;
    selector.onchange = () => { selectedId = selector.value; page = 0; redraw(); };
    const options = group.product === "KOSPI200_OPTIONS";
    const fields = options ? optionFields : futureFields;
    const labels = options ? ["콜 미결제약정", "풋 미결제약정", "콜 거래량", "풋 거래량"] : ["선물 미결제약정", "선물 거래량"];
    const pages = Math.ceil(group.rows.length / 12);
    const rows = group.rows.slice(page * 12, (page + 1) * 12).map(row =>
      [row.date, (row.oiDate || "기준일 미표기") + " · " + timings[row.timing],
        ...fields.map(k => row[k] === null ? "—" : quantity(row[k], "", 0))]);
    body.append(selector, create("p", { className: "meta" },
      "최근 보고 거래일 " + group.rows[0].date + " · " + group.rows.length + "거래일 · 계약 수 기준 · ",
      sourceLink("KRX OPEN API", "https://openapi.krx.co.kr/")),
      table(["보고 거래일", "미결제약정 기준", ...labels], rows, { label: "개인 KRX 일별 계약 수", numeric: fields.map((_, i) => i + 2) }));
    if (pages > 1) {
      const pager = create("div", { className: "action-row" });
      for (const [label, step] of [["이전", -1], ["다음", 1]]) {
        const button = create("button", { className: "button", type: "button", text: label, disabled: page + step < 0 || page + step >= pages });
        button.onclick = () => { page += step; redraw(); };
        pager.append(button);
      }
      pager.append(create("span", { className: "meta", text: (page + 1) + " / " + pages }));
      body.append(pager);
    }
  };
  redraw();
  return card;
}
