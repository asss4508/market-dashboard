import test from 'node:test';
import assert from 'node:assert/strict';
import { selectFlow, comparisonLabel, withPersonalHistory, observationSource } from '../ui/market.mjs';

test('yield provenance follows the displayed observation, including primary-only history', () => {
  const fred = {name:'FRED'}, treasury = {name:'미국 재무부'};
  const series = {source:fred, deliverySources:{fred, treasury}, latestDeliverySource:treasury};
  assert.equal(observationSource(series), treasury);
  assert.equal(observationSource(series, {deliverySource:'treasury'}), treasury);
  assert.equal(observationSource(series, {date:'2026-12-01'}), fred);
  assert.equal(observationSource({source:fred}), fred);
});

function line(id, date, extra={}) {
  return {id, unit:'억원', scope:'코스피+코스닥', frequency:'daily',
    points:[{date, value:7}], ...extra};
}

test('personal flows keep dated public history, prefer public overlaps and fill only observed days', () => {
  const pub = line('institution_net', '2026-10-14', { source:{name:'KRX'} });
  const local = line('institution_net_personal','2026-10-16',{ source:{name:'device'} });
  local.points = [{date:'2026-10-13',value:4},{date:'2026-10-14',value:19},{date:'2026-10-16',value:0}];
  const merged = withPersonalHistory(pub, local);
  assert.deepEqual(merged.points.map(p => [p.date,p.value]), [
    ['2026-10-13',4], ['2026-10-14',7], ['2026-10-16',0],
  ]);
  assert.equal(merged.asOf,'2026-10-16');
  assert.deepEqual(merged.sources.map(s => s.days),[1,2]);
  assert.equal(pub.points.length,1);
  assert.equal(withPersonalHistory(pub,undefined),pub);
  assert.equal(withPersonalHistory(pub,{...local,scope:'코스피'}),pub);
  assert.equal(withPersonalHistory(pub,{...local,id:'individual_net_personal'}),pub);
  assert.equal(withPersonalHistory(pub,{...local,points:[local.points[1]]}),pub);
});

test('daily foreign flows select the recent complete ECOS source without changing the archive',()=>{
  const old=line('foreign_net','2026-10-14'), recent=line('foreign_net_ecos','2026-11-26');
  old.points.unshift({date:'2020-01-02',value:9});
  const dashboard={series:{foreign_net:old,foreign_net_ecos:recent}};
  const before=JSON.stringify(dashboard);
  assert.equal(selectFlow(dashboard,'foreign_net'),'foreign_net_ecos');
  assert.equal(JSON.stringify(dashboard),before);
});

test('source selection never replaces aggregate daily won flows with monthly, one-market or quantity observations',()=>{
  for(const extra of [{frequency:'monthly'},{scope:'코스피'},{unit:'계약'},{points:[]}]) {
    const dashboard={series:{foreign_net:line('foreign_net','2026-10-14'),
      foreign_net_ecos:line('foreign_net_ecos','2026-11-26',extra)}};
    assert.equal(selectFlow(dashboard,'foreign_net'),'foreign_net');
  }
  assert.equal(selectFlow({series:{}},'institution_net'),'institution_net');
});

test('comparison labels identify real previous observations including missing months and year transitions',()=>{
  assert.equal(comparisonLabel('2026-11-26','2026-11-25','daily'),'11.25 대비');
  assert.equal(comparisonLabel('2026-01-02','2025-12-30','daily'),'2025.12.30 대비');
  assert.equal(comparisonLabel('2026-10-31','2026-09-30','monthly'),'전월 대비');
  assert.equal(comparisonLabel('2026-10-31','2026-08-31','monthly'),'2026.08 대비');
});
