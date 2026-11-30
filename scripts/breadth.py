"""Read published market aggregates, dated by the quote session, not release day."""
import json
import re
from datetime import date, datetime

from data_pipeline import CollectionError, KST

BASE = "https://aikstockdata.com/data/public/"
COUNTS = {"breadth_up": "up", "breadth_down": "down", "breadth_flat": "flat", "breadth_total": "total"}
KEYS = (*COUNTS, "breadth_up_pct", "breadth_high52", "breadth_low52")


def parse_release(payload, today):
    day = date.fromisoformat(payload["quote_as_of_iso"])
    release = datetime.fromisoformat(payload["generated_at"])
    if (payload["license"]["id"] != "aiksd-public-1.1" or release.tzinfo is None
            or not day <= release.astimezone(KST).date() <= today
            or day.strftime("%Y%m%d") != payload["quote_as_of"]):
        raise ValueError("publication date or attribution")
    breadth = payload["market_breadth"]
    nums = {k: breadth[field] for k, field in COUNTS.items()}
    records = payload["highs_lows_52w"]
    nums.update(breadth_high52=records["n_high"], breadth_low52=records["n_low"])
    total = nums["breadth_total"]
    if (any(type(v) is not int or not 0 <= v <= total for v in nums.values())
            or total <= 0 or total != sum(nums[k] for k in ("breadth_up", "breadth_flat", "breadth_down"))):
        raise ValueError("invalid counts")
    nums["breadth_up_pct"] = round(100 * nums["breadth_up"] / total, 2)
    return day.isoformat(), release.isoformat(), nums


def collect_breadth(dashboard, client, backfill=False):
    def save(doc):
        day, published, values = parse_release(doc, dashboard.today)
        for key, value in values.items():
            dashboard.success(key, [(day, value)])
            dashboard.observations[key][day]["availableAt"] = published
        return day

    try:
        latest = json.loads(client.get("breadth-today", BASE + "today.json"))
        newest = save(latest)
        # A catalog refresh also recovers gaps after a missed scheduled run.
        dates = json.loads(client.get("breadth-index", BASE + "index.json"))["daily_archive"]["today_available_dates"]
        seen = {p["availableAt"][:10].replace("-", "") for p in dashboard.observations["breadth_total"].values()
                if p.get("availableAt")}
        for ref in sorted(set(dates)):
            if not isinstance(ref, str) or not re.fullmatch(r"\d{8}", ref):
                raise ValueError("invalid archive date")
            if ref in seen and not backfill:
                continue
            doc = json.loads(client.get("breadth-" + ref, BASE + "daily/today_" + ref + ".json"))
            # The live publication is authoritative for its own observation date.
            if doc["quote_as_of_iso"] != newest:
                save(doc)
    except (CollectionError, KeyError, ValueError, AttributeError, TypeError) as exc:
        error = exc if isinstance(exc, CollectionError) else CollectionError("invalid_response", "시장확산도 공표 날짜 또는 종목 수를 검증하지 못했습니다.")
        for key in KEYS:
            dashboard.failure(key, error)
