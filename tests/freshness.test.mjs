import assert from "node:assert/strict";
import test from "node:test";
import { seriesFreshness } from "../ui/freshness.mjs";

test("a weekend snapshot and a recent collection attempt cannot hide old observations", () => {
  const line = { points: [{ date: "2026-11-19", value: 0 }, { date: "2026-11-29", value: null }],
    asOf: "2026-11-29", expectedLagDays: 4, status: "closed", lastAttemptAt: "2026-11-29T19:00:00+09:00" };
  const today = "2026-11-29";
  assert.equal(seriesFreshness(line, today).date, "2026-11-19");
  assert.equal(seriesFreshness(line, today).code, "delayed");
  assert.equal(seriesFreshness({ ...line, expectedLagDays: 45 }, today).code, "current");
  assert.equal(seriesFreshness({ ...line, lastAttemptAt: null }, today).code, "archive");
  assert.equal(seriesFreshness({ ...line, error: "timeout" }, today).code, "error");
  assert.equal(seriesFreshness({ ...line, points: [] }, today).code, "missing");
});
