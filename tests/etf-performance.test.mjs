import test from "node:test";
import assert from "node:assert/strict";
import { comparisonWindow, issuerMedians, rankedPeriod } from "../ui/etf-performance.mjs";

const tickers = ["A","B","C","D","E","F","G"];
const funds = tickers.map((ticker,i) => ({ ticker, name:ticker, issuer:i % 2 ? "Two" : "One" }));
const end = "2026-11-27", week = { start:"2026-11-20", end };
const data = { asOf:end, windows:{week, inception:{start:null,end}}, funds:Object.fromEntries(tickers.map((ticker,i) =>
  [ticker,{asOf:end, periods:{week:{...week, value:[2,2,-1,0,null,20,25][i]},
    inception:{start:"202" + i + "-05-04",end,value:i}}}])) };
data.funds.F.periods.week.start = "2026-11-19";
data.funds.G.periods.week.end = "2026-11-26";

test("period ranks use common dates, keep zero, leave gaps after ties and exclude missing values", () => {
  const { ordered, ranks } = rankedPeriod(funds,data,"week",comparisonWindow(data,"week"));
  assert.deepEqual(ordered.map(x => x.fund.ticker),["A","B","D","C"]);
  assert.deepEqual([...ranks.values()],[1,1,3,4]);
  assert.deepEqual(issuerMedians(ordered),[{name:"Two",count:2,value:1},{name:"One",count:2,value:0.5}]);
});

test("inception can have different starts while a fixed 2026 window survives later years", () => {
  assert.equal(rankedPeriod(funds,data,"inception",comparisonWindow(data,"inception")).ordered.length,7);
  const later = {...data,asOf:"2027-01-04",windows:{...data.windows,year2026:{start:"2025-12-30",end:"2026-12-30"}}};
  assert.equal(comparisonWindow(later,"week"),null);
  assert.equal(comparisonWindow(later,"year2026").end,"2026-12-30");
  assert.deepEqual(rankedPeriod(funds,later,"week",null).ordered,[]);
});

test("dated verified cache ranks only for applicable windows", () => {
  const alternateEnd = "2026-11-26", w = {start:"2026-11-19",end:alternateEnd};
  const snap = {asOf:alternateEnd,windows:{week:w},funds:{}};
  for (const f of funds.slice(0,3)) {
    snap.funds[f.ticker] = {asOf:alternateEnd,status:"current",periods:{week:{...w,value:4}}};
  }
  snap.funds.B.status = "cached";
  snap.funds.C.asOf = "2026-11-25";
  snap.funds.C.status = "cached";
  const selected = rankedPeriod(funds,snap,"week",comparisonWindow(snap,"week"));
  assert.deepEqual([...selected.ranks],[["A",1],["B",1]]);
  assert.deepEqual(issuerMedians(selected.ordered),[{name:"One",count:1,value:4},{name:"Two",count:1,value:4}]);
  const year2026 = {start:"2025-12-30",end:"2026-12-30"};
  const later = {asOf:"2027-01-04",windows:{year2026},funds:{A:{asOf:year2026.end,status:"cached",periods:{year2026:{...year2026,value:12}}}}};
  assert.deepEqual([...rankedPeriod(funds,later,"year2026",comparisonWindow(later,"year2026")).ranks],[["A",1]]);
});
