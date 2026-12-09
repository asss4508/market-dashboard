import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { calculateBreadth, parseBreadthCsv } from "../ui/breadth-ma.mjs";

const root = new URL("../", import.meta.url);
const cache = new URL("outputs/breadth-quotes/", root);
const output = new URL("data/breadth-averages.json", root);
const source = "https://aikstockdata.com/data/public/";

async function download(path) {
  const response = await fetch(source + path, { signal: AbortSignal.timeout(30000) });
  if (!response.ok) throw Error("Stock quote archive HTTP " + response.status);
  return response;
}

const catalog = await (await download("index.json")).json();
if (catalog.license?.id !== "aiksd-public-1.1") throw Error("Unexpected stock archive terms");
const available = new Set(catalog.daily_archive.quotes_available_dates);
if (!available.size || [...available].some(day => !/^\d{8}$/.test(day))) throw Error("Invalid stock archive dates");
const recent = new Set([...available].sort().slice(-2));
const dashboard = JSON.parse(await readFile(new URL("data/dashboard.json", root)));
const kosdaq = new Set(dashboard.series.kosdaq_ecos.points.map(p => p.date));
const sessions = dashboard.series.kospi_ecos.points.map(p => p.date).filter(day => kosdaq.has(day)).slice(-230);
await mkdir(cache, { recursive: true });
const files = new Map();
const pending = [...sessions];
async function collect() {
  while (pending.length) {
    const day = pending.shift();
    const stamp = day.replaceAll("-", "");
    const path = new URL(stamp + ".csv", cache);
    let csv;
    try { csv = await readFile(path, "utf8"); }
    catch (error) {
      if (error.code !== "ENOENT") throw error;
      if (!available.has(stamp)) continue;
    }
    if (csv === undefined || recent.has(stamp)) {
      csv = await (await download("daily/quotes_" + stamp + ".csv")).text();
      files.set(day, parseBreadthCsv(csv, day));
      await writeFile(path, csv);
    } else files.set(day, parseBreadthCsv(csv, day));
  }
}
await Promise.all([collect(), collect(), collect()]);
const fresh = calculateBreadth(sessions, files);
if (!fresh.length) throw Error("No matching stock quotes and market sessions");
let history = [];
try { history = JSON.parse(await readFile(output)).rows; }
catch (error) { if (error.code !== "ENOENT") throw error; }
if (history.at(-1)?.day > fresh.at(-1).day) throw Error("Latest breadth observation regressed");
const rows = new Map(history.map(row => [row.day, row]));
for (const row of fresh) {
  const previous = rows.get(row.day);
  if (previous) row.windows = row.windows.map((win, i) =>
    !win.ready && previous.windows[i].ready ? previous.windows[i] : win);
  rows.set(row.day, row);
}
const sorted = [...rows.values()].sort((a, b) => a.day.localeCompare(b.day));
const result = { schemaVersion: 1, asOf: sorted.at(-1).day, sourceUrl: source + "index.json", rows: sorted };
const temp = new URL("data/breadth-averages.tmp", root);
await writeFile(temp, JSON.stringify(result) + "\n");
await rename(temp, output);
console.log("Market breadth:", result.asOf, sorted.at(-1).covered, "listed stocks");
