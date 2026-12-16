"""Validate public artifacts without printing payloads or credentials."""
import argparse
import json
import math
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify():
    us = json.loads((ROOT / 'data/us-derivatives.json').read_bytes())
    assert us['schemaVersion'] == 1 and set(us['series']) == {'spx_options', 'sp500_futures', 'nasdaq100_futures'}
    for key, series in us['series'].items():
        dates = [date.fromisoformat(p['date']).isoformat() for p in series['points']]
        assert dates == sorted(set(dates)) and series['asOf'] == (dates[-1] if dates else None), key
        assert series['status'] in ('current', 'cached', 'unavailable') and series['sourceUrl'].startswith('https://'), key
        for p in series['points']:
            fields = ('callVolume', 'putVolume', 'callOi', 'putOi') if key == 'spx_options' else ('openInterest',)
            assert all(p[name] is None or (type(p[name]) is int and p[name] >= 0) for name in fields), key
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
    overlap = json.loads((ROOT / 'data/etf-overlap.json').read_bytes())
    sessions = [p['date'] for p in dashboard['series']['kospi_ecos']['points']]
    if overlap.get('sessionBasis') == 'issuer_disclosures' and overlap.get('asOf') not in sessions:
        from build_etf_overlap import issuer_session
        from datetime import datetime, timedelta, timezone
        collection_day = datetime.fromisoformat(etfs['generatedAt']).astimezone(timezone(timedelta(hours=9))).date().isoformat()
        provisional = issuer_session(etfs['etfs'], sessions[-1], collection_day)
        assert provisional and overlap['asOf'] == provisional, 'ETF overlapping basket date evidence'
        sessions = [*sessions, provisional]
    verify_overlap(overlap, etfs['etfs'], sessions)
    ma = json.loads((ROOT / 'data/breadth-averages.json').read_bytes())
    dates = [r['day'] for r in ma['rows']]
    assert dates and dates == sorted(set(dates)) and dates[-1] == ma['asOf']
    for row in ma['rows']:
        assert [w['window'] for w in row['windows']] == [20, 60, 120, 200]
        for w in row['windows']:
            assert 0 <= w['above'] <= w['eligible'] <= row['covered']
            assert w['ready'] or not w['eligible']
            assert math.isclose(w['pct'], 100*w['above']/w['eligible']) if w['eligible'] else w['pct'] is None
    verify_breadth_history(ROOT / 'data/breadth-history.json')
    verify_etf_research(etfs['etfs'])
    return {'registeredSeries': len(dashboard['series']), 'availableSeries': sum(bool(s['points']) for s in dashboard['series'].values()), 'observations': count, 'funds': len(etfs['etfs']), 'comparableFunds': comparable, 'weeklyReturnFunds': ranked,
            'overlapSecurities': {key: len(period['items']) for key, period in overlap['periods'].items()}}


def verify_breadth_history(path):
    """The reconstructed breadth is optional, but when published it must be internally consistent."""
    if not path.exists():
        return
    history = json.loads(path.read_bytes())
    assert history['schemaVersion'] == 1 and history['method'] == 'reconstruction', 'breadth history kind'
    columns = history['columns']
    assert columns[:8] == ['date', 'total', 'up', 'down', 'flat', 'upPct', 'high52', 'low52'], 'breadth history columns'
    rows = [dict(zip(columns, row)) for row in history['rows']]
    dates = [row['date'] for row in rows]
    assert dates and dates == sorted(set(dates)), 'breadth history dates'
    assert (dates[0], dates[-1]) == (history['coverage']['from'], history['coverage']['to']), 'breadth history coverage'
    for row in rows:
        assert row['total'] == row['up'] + row['down'] + row['flat'] > 0, f"{row['date']}: breadth counts"
        assert math.isclose(row['upPct'], 100 * row['up'] / row['total'], abs_tol=0.01), f"{row['date']}: up share"
        for key in ('high52', 'low52'):
            assert row[key] is None or 0 <= row[key] <= row['total'], f"{row['date']}: {key}"
        for key in columns[8:]:
            assert row[key] is None or 0 <= row[key] <= 100, f"{row['date']}: {key}"


def verify_etf_research(funds):
    base = ROOT / "data"
    intel = json.loads((base / "etf-intelligence.json").read_bytes())
    capital = json.loads((base / "etf-capital.json").read_bytes())
    study = json.loads((base / "etf-signal-study.json").read_bytes())
    tickers = {f["ticker"] for f in funds}
    tracked_active = len({f["issuer"] for f in funds if f.get("strategy") == "액티브"})
    assert intel["coverage"]["trackedActiveIssuers"] == tracked_active
    assert set(capital["funds"]) == tickers and intel["coverage"]["trackedFunds"] == len(tickers)
    assert len(intel["signals"]) <= 20
    assert len({s["code"] for s in intel["signals"]}) == len(intel["signals"])
    for signal in intel["signals"]:
        assert signal["code"] in intel["stocks"] and signal["ticker"] in tickers
    for stock in intel["stocks"].values():
        for window in stock["windows"].values():
            if window is None:
                continue
            distinct = set(window["inc"]) | set(window["dec"]) | set(window["mixed"])
            assert len(distinct) == window["participants"] <= window["observed"] <= tracked_active
            assert len(distinct) == sum(len(window[k]) for k in ("inc", "dec", "mixed"))
            assert window["net"] == len(window["inc"]) - len(window["dec"])
            expected = round(100 * window["net"] / tracked_active, 2) if distinct else None
            assert window["score"] == expected
    for row in study["rows"]:
        assert row["horizon"] in (1,5,20) and row["kind"] in ("new","exit")
        assert 0 <= row["dates"] <= row["n"] and 0 <= row["benchmarkN"] <= row["n"]
        assert (row["upPct"] is None if not row["n"] else 0 <= row["upPct"] <= 100)
    for fund in capital["funds"].values():
        dates = [row["date"] for row in fund["history"]]
        assert dates == sorted(set(dates)) and fund["asOf"] == (dates[-1] if dates else None)
        for position in fund["positions"].values():
            if position["quantityDelta"] is not None:
                assert math.isclose(position["quantityDelta"], position["allocationQuantityDelta"]
                                    + position["creationQuantityDelta"], abs_tol=1e-6)
        bench = fund.get("benchmark")
        if bench:
            assert bench["from"] < bench["to"] and abs(bench["fundPct"] - bench["benchmarkPct"] - bench["excessPct"]) < .00001


def verify_overlap(data, funds, sessions):
    assert data['schemaVersion'] == 1 and set(data['periods']) == {'day', 'week', 'month'}, 'ETF overlap schema'
    active = {f['ticker']: f['issuer'] for f in funds if f['strategy'] == '액티브'}
    adjacent = set(zip(sessions, sessions[1:]))
    for events in data['events'].values():
        seen = set()
        for e in events:
            assert (e['from'], e['date']) in adjacent and e['date'] <= data['asOf'], 'overlap nonadjacent event'
            key = e['ticker'], e['date']
            assert key not in seen and e['ticker'] in active, 'duplicate or ineligible event'
            seen.add(key)
            assert e['quantityChange'] != 0 and math.isclose(e['quantityChange'], e['toQuantity'] - e['fromQuantity'], abs_tol=1e-7), 'daily quantity change'
            if e['deltaPp'] is not None:
                assert math.isclose(e['deltaPp'], e['toWeight'] - e['fromWeight'], abs_tol=1e-7), 'daily weight change'
    for key, window in data['periods'].items():
        start, end = window['from'], window['to']
        assert start in sessions and end == data['asOf'] and end in sessions and start < end, 'overlap window'
        pairs = sessions.index(end) - sessions.index(start)
        assert pairs == window['expectedPairs'] and (key != 'day' or pairs == 1), 'overlap session count'
        for row in window['coverage']:
            assert active[row['ticker']] == row['issuer'] and 0 <= row['observedPairs'] <= pairs, 'overlap coverage'
        codes = set()
        for item in window['items']:
            assert item['code'] not in codes, 'duplicate overlap security'
            codes.add(item['code'])
            seen = set()
            direction_counts = {}
            for e in data['events'][item['code']]:
                if start < e['date'] <= end:
                    counts = direction_counts.setdefault(e['ticker'], [0, 0])
                    counts[0 if e['quantityChange'] > 0 else 1] += 1
            for f in item['funds']:
                assert f['ticker'] not in seen and active[f['ticker']] == f['issuer'], 'overlap fund'
                seen.add(f['ticker'])
                assert [f['increases'], f['decreases']] == direction_counts[f['ticker']], 'overlap direction evidence'
                assert start < f['first'] <= f['last'] <= end, 'overlap event range'
                if f.get('deltaPp') is not None:
                    assert abs(f['deltaPp'] - (f['toWeight'] - f['fromWeight'])) < 0.00011, 'overlap weight change'
            assert seen == set(direction_counts), 'missing fund with overlap evidence'
            assert item['managers'] == len({active[t] for t in seen}) >= 2, 'overlap needs two distinct issuers'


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
