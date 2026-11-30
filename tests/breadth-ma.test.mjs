import test from "node:test";
import assert from "node:assert/strict";
import { calculateBreadth, parseBreadthCsv } from "../ui/breadth-ma.mjs";

const day = i => new Date(Date.UTC(2025,0,1+i)).toISOString().slice(0,10);
const sessions = Array.from({length:205}, (_,i) => day(i));
const csv = 'basDt,종목코드,종목명,mrktCtg,clpr,vs,trqu,lstgStCnt\r\n' +
  '20261127,005930,"기업, 이름",KOSPI,70000,100,35,999\r\n' +
  '20261127,0027D0,B,KOSDAQ,13000,0,8,84';

test("quoted bulk CSV validates both markets, actual date, identities and duplicates", () => {
  const {day:asOf,rows} = parseBreadthCsv('\uFEFF'+csv, '2026-11-27');
  assert.equal(asOf,'2026-11-27');
  assert.deepEqual(rows.get('005930'),['KOSPI',70000,100,35,999]);
  assert.throws(() => parseBreadthCsv(csv, '2026-11-26'));
  assert.throws(() => parseBreadthCsv(csv.replace('0027D0', '005930')));
  assert.throws(() => parseBreadthCsv(csv.replace('KOSDAQ','KONEX')));
});

test("every window uses consecutive dates, current eligible stocks and strict above", () => {
  const files = new Map(sessions.map((date,i) => [date, {rows:new Map([
    ['up', ['KOSPI',240+i,1,100,500]], ['down', ['KOSDAQ',500-i,-1,50,300]],
    ['flat', ['KOSPI',200,0,10,600]], ['ipo',['KOSPI',20+i,1,i>=185 ? 20 : 0,99]],
  ])}]));
  let rows = calculateBreadth(sessions, files);
  assert.deepEqual(rows[18].windows.map(r=>r.eligible), [0,0,0,0]);
  assert.equal(rows[19].windows[0].eligible,3);
  assert.deepEqual(rows.at(-1).windows.map(r=>[r.above,r.eligible]), [[2,4],[1,3],[1,3],[1,3]]);
  files.get(day(200)).rows.get('up')[4] = 501;
  files.get(day(202)).rows.get('down')[2] = 9;
  rows = calculateBreadth(sessions, files);
  assert.deepEqual(rows.at(-1).windows.map(r=>[r.above,r.eligible]), [[1,2],[0,1],[0,1],[0,1]]);
  files.delete(day(199));
  assert.ok(calculateBreadth(sessions,files).at(-1).windows.every(w => !w.eligible && w.pct === null));
});
