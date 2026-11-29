import assert from "node:assert/strict";
import test from "node:test";
import { etfCheck, sharedQuantityChanges } from "../ui/etf.mjs";

test("주말의 공시 재확인 실패와 직전 평일의 보관 자료를 구분한다", () => {
  const previous = { date: "2026-11-26", complete: true };
  const latest = { date: "2026-11-27", complete: true };
  const fund = { status: "delayed", previous, latest, comparison: { from: previous.date, to: latest.date, changes: [] } };
  const issue = { date: latest.date, code: "http_error", httpStatus: 403 };
  assert.deepEqual(etfCheck(fund, [issue]), { code: "current", label: "조회일 자료로 비교 가능", failed: true, sameDate: true,
    details: ["조회 대상 2026-11-27 · 공시 재확인 실패 · HTTP 403"] });
  const older = etfCheck(fund, [{ ...issue, date: "2026-11-30" }]);
  assert.equal(older.label, "보관 자료로 비교 가능");
  assert.equal(older.sameDate, false);
  assert.match(older.details[0], /조회 실패/);
  assert.equal(etfCheck({ status: "missing" }, [issue]).label, "자료 없음");
  assert.equal(etfCheck({ ...fund, status: "current" }).failed, false);
  assert.equal(fund.status, "delayed");
});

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
