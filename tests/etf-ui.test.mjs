import assert from "node:assert/strict";
import test from "node:test";
import { sharedQuantityChanges } from "../ui/etf.mjs";

test("운용사별 CU 수량 방향은 두 기준일과 종목 코드가 같을 때 한 번만 집계한다", () => {
  function sample(issuer, delta, options = {}) {
    const { from = "2026-11-26", to = "2026-11-27", strategy = "액티브", code = "000001" } = options;
    return { issuer, strategy, latest: { complete: true, date: to }, previous: { complete: true, date: from },
      comparison: { from, to, changes: [{ name: "공통 종목명", code, quantityChange: delta, deltaPp: -1 }] } };
  }
  const funds = [sample("A", 3, { code: "KR7000001003" }), sample("B", -1), sample("B", 3), sample("B", 2),
    sample("C", -5), sample("D", null), sample("D", 0), sample("E", 1, { strategy: "패시브" }),
    sample("E", 1, { from: "2026-11-25" }), sample("F", 2, { code: "000002" }), sample("G", 8, { code: "" })];
  assert.deepEqual(sharedQuantityChanges(funds).items, [{name: "공통 종목명", code: "000001", total: 3,
    increase: ["A"], decrease: ["C"], mixed: ["B"]}]);
  assert.equal(sharedQuantityChanges(funds, "000002").items.length, 0);
  assert.equal(sharedQuantityChanges([]).items.length, 0);
});
