"""Latest nominal constant-maturity rates direct from the U.S. Treasury's Atom feed."""

from datetime import datetime, timedelta
from xml.etree import ElementTree

from data_pipeline import CollectionError, REGISTRY, TREASURY_TENORS, finite_number


XML_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
ATOM = "{http://www.w3.org/2005/Atom}"
DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
META = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"


def fetch_month(client, month):
    period = month.strftime("%Y%m")
    content = client.get(f"treasury-yields-{period}", XML_URL, {
        "data": "daily_treasury_yield_curve", "field_tdr_date_value_month": period,
    }, suffix="xml")
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        raise CollectionError("invalid_response", "미 재무부 XML을 해석할 수 없습니다.") from None
    if root.tag != ATOM + "feed" or root.findtext(ATOM + "title") != "DailyTreasuryYieldCurveRateData":
        raise CollectionError("unexpected_series", "미 재무부 명목 국채 수익률 표를 확인할 수 없습니다.")
    return root


def latest_rate(feed, key, month, through):
    values = {}
    for entry in feed.findall(ATOM + "entry"):
        properties = entry.find(f"{ATOM}content/{META}properties")
        if properties is None:
            raise CollectionError("invalid_response", "미 재무부 수익률 항목을 확인할 수 없습니다.")
        try:
            observed = datetime.fromisoformat(properties.findtext(DATA + "NEW_DATE") or "").date()
        except ValueError:
            raise CollectionError("invalid_date", "미 재무부 관측일을 확인할 수 없습니다.") from None
        if observed.replace(day=1) != month or observed > through:
            raise CollectionError("invalid_date", "미 재무부 응답에 요청 범위 밖의 관측일이 있습니다.")
        field = properties.find(DATA + TREASURY_TENORS[key])
        if field is None:
            raise CollectionError("unexpected_series", "미 재무부 응답에 요청한 만기 열이 없습니다.")
        if field.get(META + "null") == "true":
            continue
        if field.get(META + "type") != "Edm.Double":
            raise CollectionError("invalid_response", "미 재무부 수익률 열 형식이 변경됐습니다.")
        value = finite_number(field.text)
        if value is None or value < 0:
            raise CollectionError("invalid_value", "미 재무부 명목 국채 수익률을 확인할 수 없습니다.")
        if observed in values and values[observed] != value:
            raise CollectionError("ambiguous_rows", "미 재무부가 같은 관측일에 상충하는 수익률을 반환했습니다.")
        values[observed] = value
    if values:
        latest = max(values)
        return latest, values[latest]
    return None


def supplement_yields(dashboard, client):
    """FRED handles revisions and backfills. Direct delivery can only extend the latest date."""
    end = dashboard.today
    pending = set(TREASURY_TENORS)
    month = end.replace(day=1)
    while pending:
        try:
            feed = fetch_month(client, month)
        except CollectionError as error:
            for key in pending:
                report_failure(dashboard, key, error)
            return
        for key in sorted(pending):
            cutoff = end - timedelta(days=REGISTRY[key].expected_lag)
            try:
                observation = latest_rate(feed, key, month, end)
                if not observation and month > cutoff:
                    continue  # No publication yet this month. Try the preceding month.
                if not observation or observation[0] < cutoff:
                    raise CollectionError("no_recent_observation", "미 재무부에 최근 발표 관측값이 없습니다.")
                day, value = observation[0].isoformat(), observation[1]
                history = dashboard.observations[key]
                previous = max(history, default="")
                if day < previous:
                    raise CollectionError("older_observation", "미 재무부 관측일이 보관 중인 최신 값보다 과거입니다.")
                if day == previous and value != history[day]["value"]:
                    raise CollectionError("source_conflict", "같은 날짜의 미 재무부 수익률과 보관 값이 다릅니다.")
                dashboard.success(key, [(day, value)])
                if day > previous:
                    history[day]["deliverySource"] = "treasury"
            except CollectionError as error:
                report_failure(dashboard, key, error)
            pending.remove(key)
        month = (month - timedelta(days=1)).replace(day=1)


def report_failure(dashboard, key, alternate_error):
    # A usable primary result remains published if only the alternate is unavailable.
    if key in dashboard.failed_keys:
        primary = dashboard.diagnostics[key]
        dashboard.failure(key, CollectionError(alternate_error.code,
            f"FRED ({primary['code']}): {primary['message']} / 미국 재무부: {alternate_error}"))
