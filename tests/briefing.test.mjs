import test from "node:test";
import assert from "node:assert/strict";
import { assessSeries, buildBriefing, dashboardBefore, describe, etfHighlights } from "../ui/briefing.mjs";

function days(n, start = "2025-01-01") {
  const base = Date.parse(start + "T00:00:00Z");
  return Array.from({ length: n }, (_, i) => new Date(base + i * 86400000).toISOString().slice(0, 10));
}
function series(values, unit = "pt") {
  const dates = days(values.length);
  return { unit, points: values.map((value, i) => ({ date: dates[i], value })) };
}
// 작은 상하 진동 + 마지막 날 큰 변화
const wiggle = (n, base = 100, amp = 1) => Array.from({ length: n }, (_, i) => base + (i % 2 ? amp : -amp));

test("a large final move is measured against the prior year of daily changes", () => {
  const values = [...wiggle(300), 120];
  const item = assessSeries(series(values), { id: "x", label: "X", mode: "pct", extreme: true });
  assert.ok(item.z > 5, "z=" + item.z);
  assert.equal(item.extreme, "high");
  assert.equal(item.previous, values.at(-2));
});

test("short histories are skipped rather than scored", () => {
  assert.equal(assessSeries(series(wiggle(40)), { id: "x", label: "X", mode: "pct" }), null);
  assert.equal(assessSeries(undefined, { id: "x", label: "X", mode: "pct" }), null);
});

test("level mode compares the value itself and rate changes are shown in bp", () => {
  const flow = assessSeries(series([...wiggle(300, 0, 10), -100], "억원"), { id: "f", label: "외국인", mode: "level" });
  assert.ok(flow.z < -5);
  const rate = assessSeries(series([...wiggle(300, 3, 0.01), 3.2], "%"), { id: "r", label: "금리", mode: "diff" });
  assert.match(describe(rate)[0], /bp/);
});

test("briefing ranks movers, flags notable ones, ignores stale series and reports score changes", () => {
  const calm = series(wiggle(300));
  const jump = series([...wiggle(299), 130]);
  const stale = { unit: "pt", points: series([...wiggle(299), 200]).points.map((p) => ({ ...p, date: "2020-" + p.date.slice(5) })) };
  const lookup = { kospi: calm, kosdaq: jump, usdkrw: stale };
  const research = { scores: { stress: { value: 40 } }, regime: { id: "a", label: "A" }, previousRegime: { id: "b", label: "B" } };
  const previous = { scores: { stress: { value: 35 } } };
  const result = buildBriefing((id) => lookup[id], research, previous);
  assert.equal(result.movers[0].id, "kosdaq");
  assert.equal(result.movers[0].notable, true);
  assert.ok(!result.movers.some((item) => item.id === "usdkrw"));
  assert.equal(result.scores.find((s) => s.id === "stress").change, 5);
  assert.deepEqual(result.regimeChanged, { from: "B", to: "A" });
});

test("dashboardBefore drops the latest session for the previous-day recomputation", () => {
  const dashboard = { series: { a: { points: [{ date: "2026-01-01", value: 1 }, { date: "2026-01-02", value: 2 }] } } };
  const before = dashboardBefore(dashboard, "2026-01-02");
  assert.equal(before.series.a.points.length, 1);
  assert.equal(before.series.a.asOf, "2026-01-01");
  assert.equal(dashboard.series.a.points.length, 2);
});

test("ETF highlights keep signal order and resolve names", () => {
  const items = etfHighlights({ signals: [{ code: "A", changePp: 1 }, { code: "B", changePp: -1 }], stocks: { A: { name: "에이" } } }, 1);
  assert.deepEqual(items.map((i) => i.name), ["에이"]);
});
