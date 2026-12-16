import test from "node:test";
import assert from "node:assert/strict";
import { PUBLISHED, REBUILT, averagePoints, historyPoints, rollingMean, spliceRebuilt } from "../ui/breadth-history.mjs";

const history = {
  columns: ["date", "total", "up", "high52"],
  rows: [["2026-10-16", 2700, 1000, null], ["2026-10-17", 2701, 900, 12], ["2026-10-19", 2702, 800, 14]],
};

test("history columns become dated points and empty days are dropped", () => {
  assert.deepEqual(historyPoints(history, "high52"), [{ date: "2026-10-17", value: 12 }, { date: "2026-10-19", value: 14 }]);
  assert.deepEqual(historyPoints(history, "date"), []);
  assert.deepEqual(historyPoints(history, "missing"), []);
  assert.deepEqual(historyPoints(null, "up"), []);
});

test("only moving-average windows with enough sessions are used", () => {
  const averages = { rows: [
    { day: "2026-11-19", windows: [{ window: 20, ready: false, pct: null }] },
    { day: "2026-11-20", windows: [{ window: 20, ready: true, pct: 61.5 }, { window: 60, ready: false, pct: null }] },
  ] };
  assert.deepEqual(averagePoints(averages, 20), [{ date: "2026-11-20", value: 61.5 }]);
  assert.deepEqual(averagePoints(averages, 60), []);
});

test("published observations win from their first date and every point keeps its source", () => {
  const published = { id: "breadth_up", source: { name: "공표" }, points: [{ date: "2026-10-19", value: 805 }, { date: "2026-10-20", value: 700 }] };
  const line = spliceRebuilt(published, historyPoints(history, "up"), { rebuilt: { name: "재계산" } });
  assert.deepEqual(line.points.map((p) => [p.date, p.value, p.deliverySource]), [
    ["2026-10-16", 1000, REBUILT], ["2026-10-17", 900, REBUILT], ["2026-10-19", 805, PUBLISHED], ["2026-10-20", 700, PUBLISHED],
  ]);
  assert.equal(line.rebuiltUntil, "2026-10-17");
  assert.deepEqual(line.deliverySources, { [PUBLISHED]: { name: "공표" }, [REBUILT]: { name: "재계산" } });
  assert.equal(line.id, "breadth_up");
});

test("without published observations the reconstruction fills the whole line", () => {
  const line = spliceRebuilt({ id: "x", points: [] }, historyPoints(history, "up"), {});
  assert.equal(line.points.length, 3);
  assert.equal(line.rebuiltUntil, "2026-10-19");
  assert.equal(spliceRebuilt({ id: "x", points: [{ date: "2026-10-01", value: 1 }] }, [], {}).rebuiltUntil, null);
});

test("rolling means start once n sessions exist", () => {
  const points = [1, 2, 3, 4, 5].map((value, i) => ({ date: "2026-01-0" + (i + 1), value }));
  assert.deepEqual(rollingMean(points, 3), [
    { date: "2026-01-03", value: 2 }, { date: "2026-01-04", value: 3 }, { date: "2026-01-05", value: 4 },
  ]);
  assert.deepEqual(rollingMean(points.slice(0, 2), 3), []);
});
