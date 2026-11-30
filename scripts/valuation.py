"""Daily cross-sectional stock multiples and price-only estimates for the KOSPI."""
import json
import math
from datetime import date, datetime, time
from statistics import median

from data_pipeline import AIK_SCREEN, CollectionError, KST


MARKETS = ("KOSPI", "KOSDAQ")
MEASURES = ("pe_ttm", "pb")
SCREEN_KEYS = tuple(f"{m.lower()}_{v}_median" for m in MARKETS for v in MEASURES)


def screen_medians(payload, now):
    if payload["schema_version"] != "1.0" or payload["license"]["id"] != "aiksd-public-1.1":
        raise ValueError("Unknown valuation dataset definition")
    day = date.fromisoformat(payload["as_of_iso"])
    publication = datetime.strptime(payload["generated_kst"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    if day.strftime("%Y%m%d") != payload["as_of"] or day > publication.date() or publication > now:
        raise ValueError("Invalid snapshot date")
    fields, rows = payload["fields"], payload["rows"]
    required = {"code", "market", "no_trade_days", *MEASURES}
    if len(set(fields)) != len(fields) or not required.issubset(fields) or len(rows) != payload["count"]:
        raise ValueError("Incomplete valuation snapshot")
    seen, eligible = set(), {m: 0 for m in MARKETS}
    samples = {(m, v): [] for m in MARKETS for v in MEASURES}
    for row in rows:
        if len(row) != len(fields):
            raise ValueError("Invalid valuation row length")
        entry = dict(zip(fields, row))
        code, market = entry["code"], entry["market"]
        if not isinstance(code, str) or not code or code in seen or market not in (*MARKETS, "KONEX"):
            raise ValueError("Invalid stock identity or market")
        seen.add(code)
        if market not in MARKETS or type(entry["no_trade_days"]) is not int or entry["no_trade_days"] != 0:
            continue
        eligible[market] += 1
        for v in MEASURES:
            value = entry[v]
            if value is None:
                continue
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("Invalid valuation multiple")
            if value > 0:
                samples[market, v].append(value)
    aggregates = {
        f"{m.lower()}_{v}_median": (round(median(values), 6), {"sampleCount": len(values), "tradedCount": eligible[m]})
        for (m, v), values in samples.items() if values
    }
    return day.isoformat(), publication.isoformat(), aggregates


def collect_screen(dashboard, client):
    try:
        raw = client.get("market-valuation-screen", AIK_SCREEN.url)
        day, published, aggregates = screen_medians(json.loads(raw), dashboard.now)
    except (ValueError, KeyError, TypeError, CollectionError) as exc:
        error = exc if isinstance(exc, CollectionError) else CollectionError("invalid_response", "종목 배수 파일의 기준일·표본·필드 검증에 실패했습니다.")
        for key in SCREEN_KEYS:
            dashboard.failure(key, error)
        return
    for key in SCREEN_KEYS:
        previous = dashboard.observations[key]
        if previous and (day < max(previous) or (previous.get(day, {}).get("availableAt") or "") > published):
            dashboard.failure(key, CollectionError("stale_snapshot", "더 최근에 검증한 종목 배수 자료를 유지합니다."))
            continue
        if key not in aggregates:
            dashboard.failure(key, CollectionError("no_observations", "해당 시장에서 체결된 양의 유효 배수 표본을 확보하지 못했습니다."))
            continue
        value, basis = aggregates[key]
        dashboard.success(key, [(day, value)])
        point = dashboard.observations[key][day]
        point.update(availableAt=published, valuationBasis=basis)


def update_price_estimates(dashboard):
    """Append confirmed closes, using a monthly multiple known by the session close."""
    market = dashboard.observations["kospi_ecos"]
    monthly_closes = dashboard.observations["kospi_close_monthly"]
    last_trade = {}
    for session in sorted(market):
        last_trade[session[:7]] = market[session]
    for monthly_key, estimate_key in (("kospi_per_monthly", "kospi_per_price_estimate"),
                                     ("kospi_dividend_monthly", "kospi_dividend_price_estimate")):
        anchors = []
        for month, multiple in dashboard.observations[monthly_key].items():
            close = monthly_closes.get(month)
            known = multiple.get("availableAt") or multiple.get("collectedAt")
            observed = last_trade.get(month[:7])
            if (close and observed and close["value"] == observed["value"] > 0 and multiple["value"] >= 0
                    and known and observed.get("collectedAt")):
                # The monthly price confirms which archived daily close ended the month.
                # Use the known horizon of the actual price and of the reported multiple.
                known_at = max(datetime.fromisoformat(known), datetime.fromisoformat(observed["collectedAt"]))
                anchors.append((month, known_at, multiple, close))
        anchors.sort(key=lambda a: a[0], reverse=True)
        for session, price in market.items():
            if not price.get("collectedAt") or price["value"] <= 0:
                continue
            trading_day = date.fromisoformat(session)
            session_end = datetime.combine(trading_day, time(15, 30), tzinfo=KST)
            for month, known, multiple, close in anchors:
                age = (trading_day - date.fromisoformat(month)).days
                if age > 62:
                    break
                if age <= 0 or known > session_end:
                    continue
                ratio = price["value"] / close["value"]
                value = multiple["value"] * ratio if monthly_key == "kospi_per_monthly" else multiple["value"] / ratio
                available = max(t for t in (price.get("availableAt") or price["collectedAt"], known.isoformat(), close.get("availableAt") or close["collectedAt"]) if t)
                dashboard.put(estimate_key, session, round(value, 6), available, available)
                dashboard.observations[estimate_key][session]["valuationBasis"] = {"month": month, "close": close["value"], "multiple": multiple["value"]}
                break
        attempts = [dashboard.attempts[k] for k in (monthly_key, "kospi_ecos", "kospi_close_monthly") if k in dashboard.attempts]
        dashboard.attempts[estimate_key] = (max((at for at, _ in attempts if at), default=None),
                                            next((error for _, error in attempts if error), None))
