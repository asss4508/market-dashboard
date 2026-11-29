"""Validate public artifacts without printing payloads or credentials."""
import argparse
import json
import math
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify():
    dashboard = json.loads((ROOT / 'data/dashboard.json').read_text(encoding='utf-8'))
    count = 0
    for key, series in dashboard['series'].items():
        assert series['id'] == key, f'{key}: identity'
        assert series['source']['url'].startswith('https://'), f'{key}: source'
        previous = ''
        for point in series['points']:
            current = point['date']
            date.fromisoformat(current)
            assert previous < current, f'{key}: duplicate or unsorted date'
            assert isinstance(point['value'], (int, float)) and math.isfinite(point['value']), f'{key}: invalid number'
            previous = current
            count += 1
        assert series['asOf'] == (previous or None), f'{key}: asOf'
    etfs = json.loads((ROOT / 'data/etf-changes.json').read_text(encoding='utf-8'))
    comparable = 0
    assert len({row['ticker'] for row in etfs['etfs']}) == len(etfs['etfs']), 'duplicate ETF ticker'
    for etf in etfs['etfs']:
        assert etf.get('strategy') in {'액티브', '패시브'}, f"{etf['id']}: strategy"
        for snapshot in (etf.get('previous'), etf.get('latest')):
            if not snapshot:
                continue
            assert snapshot['totalRows'] == len(snapshot['holdings']), f"{etf['id']}: rows"
            assert len({h['code'] for h in snapshot['holdings']}) == len(snapshot['holdings']), f"{etf['id']}: duplicate code"
            for h in snapshot['holdings']:
                for field in ('weightPct', 'quantity', 'marketValue'):
                    value = h.get(field)
                    assert value is None or math.isfinite(value), f"{etf['id']}: nonfinite {field}"
        comparison = etf.get('comparison')
        if not comparison:
            continue
        assert etf['previous']['complete'] and etf['latest']['complete'], f"{etf['id']}: incomplete comparison"
        assert comparison['from'] < comparison['to'], f"{etf['id']}: dates"
        counts = {k: 0 for k in ('entry', 'increase', 'decrease', 'exit', 'unchanged')}
        for change in comparison['changes']:
            counts[change['kind']] += 1
            if all(change.get(k) is not None for k in ('previousWeight', 'newWeight', 'deltaPp')):
                assert abs(change['newWeight'] - change['previousWeight'] - change['deltaPp']) < 0.0001, f"{etf['id']}: weight identity"
            assert change['priceEffectUnknown'] is True
        assert counts == comparison['counts'], f"{etf['id']}: counts"
        comparable += 1
    returns = json.loads((ROOT / 'data/etf-returns.json').read_text(encoding='utf-8'))
    assert returns['basis'] == 'nav_change', 'ETF return calculation basis'
    ranked = verify_return_window(returns, etfs['etfs'], returns['marketSession'])
    for day, snapshot in returns.get('alternateDates', {}).items():
        assert day != returns['asOf'] and day == snapshot['asOf'], 'alternate valuation date'
        verify_return_window(snapshot, etfs['etfs'], returns['marketSession'])
    return {'registeredSeries': len(dashboard['series']), 'availableSeries': sum(bool(s['points']) for s in dashboard['series'].values()), 'observations': count, 'funds': len(etfs['etfs']), 'comparableFunds': comparable, 'weeklyReturnFunds': ranked}


def verify_return_window(returns, etfs, session):
    periods = {'week', 'month', 'year', 'ytd', 'year2026', 'inception'}
    assert set(returns['windows']) == periods, 'ETF return horizons'
    assert date.fromisoformat(returns['asOf']) <= date.fromisoformat(session), 'ETF valuation date'
    assert set(returns['funds']) == {f['ticker'] for f in etfs}, 'ETF return universe'
    ranked = 0
    for etf in etfs:
        row = returns['funds'][etf['ticker']]
        assert row['sourceUrl'] == etf['sourceUrl'] and set(row['periods']) == periods, 'ETF return source or horizons'
        for key, period in row['periods'].items():
            value = period['value']
            if value is None:
                assert period.get('reason'), 'missing ETF return without reason'
                continue
            assert isinstance(value, (int, float)) and math.isfinite(value) and value >= -100, 'ETF return value'
            assert date.fromisoformat(period['start']) <= date.fromisoformat(period['end']) <= date.fromisoformat(row['asOf']), 'ETF observation dates'
            if key == 'inception':
                assert period['start'] == row['listingDate'], 'ETF inception baseline'
            if key == 'week' and all(period[k] == returns['windows'][key][k] for k in ('start', 'end')):
                ranked += 1
    return ranked


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--markdown', action='store_true')
    args = parser.parse_args()
    result = verify()
    print('\n'.join(f'- {k}: {v}' for k, v in result.items()) if args.markdown else json.dumps(result))
