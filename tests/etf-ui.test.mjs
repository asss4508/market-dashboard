import assert from "node:assert/strict";
import test from "node:test";
import { etfCheck } from "../ui/etf.mjs";
import { selectedOverlap, weightRange } from "../ui/etf-overlap.mjs";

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

test("공통 종목은 선택된 액티브 ETF에서 운용사별로 다시 집계한다", () => {
  const fund = (ticker,issuer,strategy="액티브") => ({ticker,issuer,strategy,name:ticker});
  const funds = [fund("a","A"),fund("b1","B"),fund("b2","B"),fund("c","C"),fund("d","D","패시브")];
  const changes = [
    {ticker:"a",increases:2,decreases:1,deltaPp:-0.5},
    {ticker:"b1",increases:1,decreases:0,deltaPp:-1.09678},
    {ticker:"b2",increases:0,decreases:2,deltaPp:1.09234},
    {ticker:"c",increases:1,decreases:0,deltaPp:null},
    {ticker:"d",increases:0,decreases:3,deltaPp:-0.6},
  ];
  const period = {items:Array.from({length:17},(_,i)=>({code:"X"+i,name:"종목 "+i,funds:changes})),
    coverage:funds.map(f=>({ticker:f.ticker,observedPairs:2}))};
  const res = selectedOverlap(period,funds);
  assert.equal(res.items.length,17);
  assert.equal(res.coverage.length,4);
  assert.deepEqual(res.items[0].groups,{increase:["C"],decrease:[],mixed:["A","B"]});
  assert.equal(weightRange(res.items[0].byIssuer.get("B")),"-1.10%p ~ +1.09%p · 2/2개 ETF");
  assert.equal(weightRange(res.items[0].byIssuer.get("C")),"기간 비중 미확보");
  const partial = selectedOverlap(period,funds.slice(0,2),"종목 12");
  assert.equal(partial.items.length,1);
  assert.deepEqual(partial.items[0].groups,{increase:["B"],decrease:[],mixed:["A"]});
  assert.equal(selectedOverlap(period,[funds[1],funds[2]]).items.length,0);
  assert.equal(selectedOverlap(undefined,funds).items.length,0);
});
