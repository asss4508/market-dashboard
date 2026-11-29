"""Read the dated creation baskets displayed in SOL ETF's 구성종목 tab."""

import json
import re


FUNDS = {"sol429980": "210919", "sol455860": "210981", "sol455850": "210980", "sol464610": "211015"}
ENDPOINT = "https://www.soletf.com/api/fund/pdfList"
CASH_CODES = {"CASH00000001", "KRD010010001"}


def collect(reader, fund, day, at, holding, snapshot):
    fund_id = FUNDS[fund]
    day_key = day.strftime("%Y%m%d")
    data = json.loads(reader.get(fund, day, ENDPOINT, {"fund_cd": fund_id, "work_dt": day_key}))
    if not isinstance(data, list):
        raise ValueError("unexpected SOL basket")
    if not data:
        return None
    rows = []
    for item in data:
        if (item["ETF_CD6"], item["FUND_CD"], item["WORK_DT"]) != (fund[3:], fund_id, day_key):
            raise ValueError("SOL basket identity or publication date mismatch")
        code, name = item["STOCK_CODE"], item["SEC_NM"]
        weight = item["WT_DISP"].strip()
        if weight and not re.fullmatch(r"-?\d+(?:\.\d+)?%", weight):
            raise ValueError("invalid SOL percentage")
        is_cash = code in CASH_CODES
        row = holding(code, "현금" if is_cash else name, item["QTY"], item["PRICE"], weight.rstrip("%"))
        row["name"] = name
        rows.append(row)
    return snapshot(day, rows, len(data), at)
