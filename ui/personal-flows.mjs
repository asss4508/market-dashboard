import { create, koreaDate, sourceLink, toDay } from "./dom.mjs";

const npay = { name: "Npay 증권 · 이 기기", url: "https://stock.naver.com/market/stock/kr/trend/trader",
  access: "개인용 파일 · KRX 시장 기준", license: "이 브라우저에서만 표시" };
const eod = { name: "다음 금융 · 트레이더AI 마감 대조", url: "https://finance.daum.net/domestic/investors",
  access: "개인용 파일 · 두 원문의 KRX 일별 순매수 대조", license: "이 브라우저에서만 표시" };
const eodReference = "https://trader.ai.kr/market/investor-flow";
const metrics = [["institution", "기관"], ["individual", "개인"]];

export function personalSeries(data, collectedAt, today = koreaDate()) {
  if (!data || Array.isArray(data) || typeof data !== "object") throw Error();
  const days = Object.keys(data).sort();
  if (!days.length || days.length > 30000) throw Error();
  const sources = new Set(days.map(day => data[day]?.source ?? "npay-krx"));
  if (sources.size !== 1 || !["npay-krx", "daum-traderai-eod"].includes([...sources][0])) throw Error();
  const source = sources.has("daum-traderai-eod") ? eod : npay;
  const series = {};
  for (const [key, label] of metrics) {
    const id = key + "_net_personal";
    const points = days.map(date => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(Date.parse(date)) ||
          new Date(date).toISOString().slice(0, 10) !== date || date > today) throw Error();
      const values = ["KOSPI", "KOSDAQ"].map(market => data[date]?.[market]?.[key]);
      const sum = values[0] + values[1];
      if (!values.every(Number.isSafeInteger) || !Number.isSafeInteger(sum)) throw Error();
      return { date, value: sum / 1e8 };
    });
    const asOf = days.at(-1);
    series[id] = { id, label: label + " 순매수", unit: "억원", scope: "코스피+코스닥", frequency: "daily",
      definition: "같은 거래일의 코스피·코스닥 순매수대금 합계", source, points, asOf,
      expectedLagDays: 4, status: toDay(today) - toDay(asOf) > 4 ? "delayed" : "current", lastAttemptAt: collectedAt };
  }
  return series;
}

// Remember only the permission-bearing directory handle. Observations stay in memory.
export async function savedDirectory(operation, handle, key = "folder") {
  const db = await new Promise((resolve, reject) => {
    const open = indexedDB.open("kr-market-personal-folder", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("settings");
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction("settings", operation === "get" ? "readonly" : "readwrite");
      const s = tx.objectStore("settings");
      const request = operation === "get" ? s.get(key) : operation === "put" ? s.put(handle, key) : s.delete(key);
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error);
    });
  } finally { db.close(); }
}

export function personalFlows(onChange) {
  let folder = null, series = null, note = "", stamp = "", version = 0, refreshing = false;
  let needsPermission = false;
  function report(message, permission = false) {
    if (note === message && needsPermission === permission) return;
    note = message;
    needsPermission = permission;
    onChange();
  }
  function readProblem(error) {
    if (error?.name === "NotFoundError") return "선택한 폴더에서 daily.json을 찾을 수 없습니다. outputs 안의 personal-flows 폴더를 선택하세요.";
    if (error?.name === "NotAllowedError" || error?.name === "SecurityError") return "브라우저에서 폴더 읽기를 허용해야 합니다. 수급 파일 열기로 daily.json을 직접 선택할 수도 있습니다.";
    if (error?.name === "InvalidDataError") return "daily.json의 형식 또는 수급 금액을 확인해 주세요.";
    return "파일을 읽지 못했습니다. 수집이 끝난 뒤 다시 읽거나 수급 파일 열기를 이용하세요.";
  }
  async function read(file, token) {
    if (token !== version) return;
    if (file.size > 8000000 || !file.size) throw new DOMException("", "InvalidDataError");
    const nextStamp = file.lastModified + "/" + file.size;
    if (stamp === nextStamp && series && !note) return;
    const contents = await file.text();
    let next;
    try { next = personalSeries(JSON.parse(contents), new Date(file.lastModified).toISOString()); }
    catch { throw new DOMException("", "InvalidDataError"); }
    if (token !== version) return;
    series = next;
    stamp = nextStamp;
    note = "";
    needsPermission = false;
    onChange();
  }
  async function refresh() {
    if (!folder || refreshing) return;
    const token = version;
    refreshing = true;
    try {
      const permission = await folder.queryPermission({ mode: "read" });
      if (token !== version) return;
      if (permission !== "granted") {
        report(permission === "prompt" ? "저장된 폴더의 읽기 권한을 확인해 주세요. 아래 버튼으로 기존 폴더를 사용할 수 있습니다."
          : "저장된 폴더의 읽기 권한이 차단되어 있습니다. 이 사이트에 읽기를 허용하거나 daily.json을 직접 여세요.", true);
        return;
      }
      const file = await (await folder.getFileHandle("daily.json")).getFile();
      await read(file, token);
    } catch (error) {
      if (token === version) report(readProblem(error), error.name === "NotAllowedError");
    } finally { refreshing = false; }
  }
  async function restore() {
    const token = version;
    try {
      const saved = await savedDirectory("get");
      if (saved && token === version) { folder = saved; await refresh(); }
    } catch { /* A browser without persistent handles can still open a file. */ }
  }
  function panel() {
    const source = series?.institution_net_personal.source;
    const displayed = series ? "마지막으로 읽은 개인 수급 기준일 " + series.institution_net_personal.asOf + "." : "현재 공개 이력을 표시합니다.";
    const status = create("p", { className: "meta", role: "status", text: note ? note + " " + displayed : (series
      ? (folder ? "폴더 연결됨 · 이 탭을 다시 열면 갱신된 파일을 읽습니다." : "파일을 한 번 불러왔습니다. 새 자료는 파일을 다시 선택하세요.")
      : "자동 수집 중인 PC에서는 personal-flows 폴더를 한 번 선택하면 기관·개인 자료가 이 화면에 반영됩니다.") });
    const file = create("input", { type: "file", accept: ".json,application/json", hidden: true });
    const openFile = create("button", { className: "button", text: "수급 파일 열기", type: "button", title: "daily.json 열기" });
    openFile.onclick = () => file.click();
    file.onchange = async () => {
      if (!file.files.length) return;
      const token = ++version;
      try {
        const chosen = file.files[0];
        stamp = "";
        await read(chosen, token);
        if (token !== version) return;
        folder = null;
        await savedDirectory("delete").catch(() => {});
        onChange();
      } catch (error) { if (token === version) report(readProblem(error), needsPermission); }
    };
    const choose = create("button", { type: "button", className: "button", text: folder ? "다른 폴더 선택" : "개인 수급 폴더 연결" });
    choose.onclick = async () => {
      const token = ++version;
      try {
        const selected = await window.showDirectoryPicker({ mode: "read", id: "market-personal-flows" });
        if (token !== version) return;
        const item = await (await selected.getFileHandle("daily.json")).getFile();
        stamp = "";
        await read(item, token);
        if (token !== version) return;
        folder = selected;
        await savedDirectory("put", selected).catch(() => { note = "현재 탭에 연결했습니다. 다음 방문에는 폴더를 다시 선택하세요."; });
        onChange();
      } catch (error) {
        if (error.name !== "AbortError" && token === version) report(readProblem(error), needsPermission);
      }
    };
    const retry = create("button", { type: "button", className: "button primary", text: needsPermission ? "기존 폴더 읽기 허용" : "다시 읽기" });
    retry.onclick = async () => {
      const selected = folder;
      const token = ++version;
      try {
        if (needsPermission && await selected.requestPermission({ mode: "read" }) !== "granted") {
          if (token === version) report("폴더 읽기가 허용되지 않았습니다. 브라우저의 파일 접근 권한을 확인하거나 수급 파일 열기를 선택하세요.", true);
          return;
        }
        const item = await (await selected.getFileHandle("daily.json")).getFile();
        await read(item, token);
      } catch (error) {
        if (token === version) report(readProblem(error), error.name === "NotAllowedError");
      }
    };
    const disconnect = create("button", { type: "button", className: "button", text: "연결 해제" });
    disconnect.onclick = async () => {
      version++; folder = null; series = null; stamp = ""; note = ""; needsPermission = false;
      await savedDirectory("delete").catch(() => {}); onChange();
    };
    return create("article", { className: "card card-pad span-12" }, create("h3", { text: "기관·개인 일별 수급" }), status,
      create("div", { className: "action-row" }, folder && note && retry, typeof window.showDirectoryPicker === "function" && choose,
        openFile, file, (series || folder) && disconnect,
        source === eod ? sourceLink("다음 금융 원문", eod.url) : sourceLink("Npay 증권 원문", npay.url),
        source === eod && sourceLink("트레이더AI 대조 원문", eodReference)));
  }
  return { panel, refresh, restore, get series() { return series; } };
}
