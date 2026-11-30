import assert from "node:assert/strict";
import test from "node:test";
import { parseLocalKrx } from "../ui/krx-personal.mjs";

const header = "date,product,scope,session,call_oi,put_oi,call_volume,put_volume,futures_oi,futures_volume,oi_date,oi_timing,source_url";
const day = "2020-01-10";
const options = '2020-01-09,KOSPI200_OPTIONS,"test, scope",regular,"1,234",-,0,45,,,2020-01-08,prior-session,';
const futures = "2020-01-09,KOSPI200_FUTURES,test,regular,,,,,40,0,,reported-unspecified,";

test("personal files keep products and sessions separate, explicit zero and missing counts", () => {
  const [regular, night, future] = parseLocalKrx([header, options, options.replace("regular", "night"), futures].join("\r\n"), day);
  assert.equal(regular.scope, "test, scope");
  assert.equal(regular.rows[0].call_oi, 1234);
  assert.equal(regular.rows[0].put_oi, null);
  assert.equal(regular.rows[0].call_volume, 0);
  assert.equal(regular.rows[0].oiDate, "2020-01-08");
  assert.equal(night.session, "night");
  assert.equal(future.rows[0].futures_volume, 0);
});

test("mismatched product counts, duplicate scopes, and invalid OI dates are rejected", () => {
  for (const invalid of [options + "\n" + options, options.replace('KOSPI200_OPTIONS', 'KOSPI200_FUTURES'),
    options.replace("2020-01-08", "2020-01-09"), options.replace("2020-01-09", "2020-02-30"),
    options.replace('"1,234"', '"1,23"')]) {
    assert.throws(() => parseLocalKrx(header + "\n" + invalid, day));
  }
});
