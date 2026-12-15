import test from "node:test";
import assert from "node:assert/strict";
import { monthEndDate, yearOverYear } from "../ui/money.mjs";

test("month ends follow the calendar, including leap years", () => {
  assert.equal(monthEndDate("2024-02"), "2024-02-29");
  assert.equal(monthEndDate("2026-02"), "2026-02-28");
  assert.equal(monthEndDate("2026-12"), "2026-12-31");
});

test("growth compares the same month of the previous year and skips gaps", () => {
  const points = [
    { date: "2025-01-31", value: 100 }, { date: "2025-02-28", value: 200 },
    { date: "2026-01-31", value: 110 }, { date: "2026-03-31", value: 300 },
  ];
  const growth = yearOverYear(points);
  assert.equal(growth.length, 1);
  assert.equal(growth[0].date, "2026-01-31");
  assert.ok(Math.abs(growth[0].value - 10) < 1e-9);
});

test("dates are normalised to month ends so monthly series line up", () => {
  const growth = yearOverYear([{ date: "2025-10-30", value: 50 }, { date: "2026-10-29", value: 55 }]);
  assert.deepEqual(growth.map((p) => p.date), ["2026-10-31"]);
});

test("missing, non-finite and non-positive bases produce no growth", () => {
  assert.deepEqual(yearOverYear(undefined), []);
  assert.deepEqual(yearOverYear([{ date: "2025-05-31", value: 0 }, { date: "2026-05-31", value: 5 }]), []);
  assert.deepEqual(yearOverYear([{ date: "2025-05-31", value: NaN }, { date: "2026-05-31", value: 5 }]), []);
});
