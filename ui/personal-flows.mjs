import { create, koreaDate, sourceLink, toDay } from "./dom.mjs";

const source = { name: "Npay 증권 · 이 기기", url: "https://stock.naver.com/market/stock/kr/trend/trader",
  access: "개인용 파일 · KRX 시장 기준", license: "이 브라우저에서만 표시" };
const metrics = [["institution", "기관"], ["individual", "개인"]];

export function personalSeries(data, collectedAt, today = koreaDate()) {
  if (!data || Array.isArray(data) || typeof data !== "object") throw Error();
  const days = Object.keys(data).sort();
  if (!days.length || days.length > 30000) throw Error();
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
async function savedDirectory(operation, handle) {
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
      const request = operation === "get" ? s.get("folder") : operation === "put" ? s.put(handle, "folder") : s.delete("folder");
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error);
    });
  } finally { db.close(); }
}

export function personalFlows(onChange) {
  let folder = null, series = null, note = "", stamp = "", version = 0, refreshing = false;
  async function read(file, token) {
    if (token !== version) return;
    if (file.size > 8000000 || !file.size) throw Error();
    const nextStamp = file.lastModified + "/" + file.size;
    if (stamp === nextStamp && series && !note) return;
    const next = personalSeries(JSON.parse(await file.text()), new Date(file.lastModified).toISOString());
    if (token !== version) return;
    series = next;
    stamp = nextStamp;
    note = "";
    onChange();
  }
  async function refresh() {
    if (!folder || refreshing) return;
    const token = version;
    refreshing = true;
    try {
      if (await folder.queryPermission({ mode: "read" }) !== "granted") throw Error();
      const file = await (await folder.getFileHandle("daily.json")).getFile();
      await read(file, token);
    } catch {
      if (token === version && !note) {
        note = "폴더를 다시 연결해 주세요. 마지막으로 읽은 자료가 있으면 그 기준일로 표시합니다.";
        onChange();
      }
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
    const status = create("p", { className: "meta", role: "status", text: note || (series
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
      } catch { status.textContent = "daily.json 형식과 두 시장의 금액을 확인해 주세요."; }
    };
    const choose = create("button", { type: "button", className: "button primary", text: folder ? "폴더 다시 연결" : "개인 수급 폴더 연결" });
    choose.onclick = async () => {
      try {
        const selected = await window.showDirectoryPicker({ mode: "read", id: "market-personal-flows" });
        const item = await (await selected.getFileHandle("daily.json")).getFile();
        const token = ++version;
        stamp = "";
        await read(item, token);
        if (token !== version) return;
        folder = selected;
        await savedDirectory("put", selected).catch(() => { note = "현재 탭에 연결했습니다. 다음 방문에는 폴더를 다시 선택하세요."; });
        onChange();
      } catch (error) {
        if (error.name !== "AbortError") status.textContent = "daily.json이 들어 있는 personal-flows 폴더를 선택하거나 수급 파일 열기를 사용하세요.";
      }
    };
    const disconnect = create("button", { type: "button", className: "button", text: "연결 해제" });
    disconnect.onclick = async () => {
      version++; folder = null; series = null; stamp = ""; note = "";
      await savedDirectory("delete").catch(() => {}); onChange();
    };
    return create("article", { className: "card card-pad span-12" }, create("h3", { text: "기관·개인 일별 수급" }), status,
      create("div", { className: "action-row" }, typeof window.showDirectoryPicker === "function" && choose,
        openFile, file, (series || folder) && disconnect, sourceLink("Npay 증권 원문", source.url)));
  }
  return { panel, refresh, restore, get series() { return series; } };
}
