"""Refresh dated, product-specific portfolio manager disclosures once per Korean day."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from io import BytesIO
from itertools import groupby
from urllib.parse import urlparse

import requests
from pypdf import PdfReader

from data_pipeline import ROOT, KST, atomic_json
from etf_managers_other import fetch as other
from etf_managers_samsung import fetch as samsung
from etf_managers_time import fetch as timefolio
from etf_sol import FUNDS as SOL_IDS


def sol(fund, session, today):
    keys = {"429980": "DU041", "455860": "E1568", "455850": "E0996", "464610": "E4855"}
    code = SOL_IDS[fund["id"]]
    url = f"https://www.shinhanfund.com/file/download/fundDocument/{code}/simple_desc"
    response = session.get(url, timeout=(6, 25))
    response.raise_for_status()
    pages = PdfReader(BytesIO(response.content)).pages
    text = "\n".join(page.extract_text(extraction_mode="layout") for page in pages[:8])
    identity = keys[fund["ticker"]]
    heading = "".join(text[:500].split())
    if f"펀드코드:{identity}" not in heading or "신한SOL" not in heading:
        raise ValueError("SOL document identity")
    match = re.search(r"효력발생일\s+(\d{4})년\s*(\d+)월\s*(\d+)일", text)
    if not match:
        raise ValueError("SOL disclosure date")
    day = date(*map(int, match.groups()))
    staff = re.findall(r"^\s*([가-힣]{2,5})\s+(?:19|20)\d\d\s+(부?책임운용역)\b", text, re.M)
    lead = [name for name, role in staff if role == "책임운용역"]
    deputy = [name for name, role in staff if role == "부책임운용역"]
    if not lead or day > today or (not deputy and not re.search(r"부책임운용전문인력[”’\"]?은지정하지않", "".join(text.split()))):
        raise ValueError("SOL role table")
    return {"lead": lead, "deputy": deputy, "asOf": day.isoformat(), "url": url}


def update_group(funds, previous, today):
    updates, failures = {}, []
    with requests.Session() as session:
        for index, fund in enumerate(funds):
            ticker = fund["ticker"]
            try:
                reader = {"TIME": timefolio, "SOL": sol, "KoAct": samsung, "KODEX": samsung}.get(fund["brand"], other)
                record = reader(fund, session, today)
                old = previous.get(ticker)
                day = date.fromisoformat(record["asOf"])
                if day > today or (old and record["asOf"] < old["asOf"]):
                    raise ValueError("superseded or future disclosure")
                if not record["lead"] or urlparse(record["url"]).scheme != "https":
                    raise ValueError("incomplete disclosure")
                for role in ("lead", "deputy"):
                    names = record[role]
                    if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names)):
                        raise ValueError("invalid role")
                if old and day.isoformat() == old["asOf"] and any(
                        old[role] is not None and old[role] != record[role] for role in ("lead", "deputy")):
                    raise ValueError("conflicting same-date disclosure")
                updates[ticker] = record
            except Exception as exc:
                print(f"::warning::{ticker}: manager disclosure could not be verified ({type(exc).__name__}).")
                failures.append(ticker)
                if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 429:
                    failures.extend(item["ticker"] for item in funds[index + 1:])
                    break
    return updates, failures


def main():
    path = ROOT / "data/etf-managers.json"
    saved = json.loads(path.read_bytes())
    now = datetime.now(KST)
    today = now.date()
    funds = json.loads((ROOT / "data/etf-changes.json").read_bytes())["etfs"]
    attempts = 0
    if saved.get("lastAttemptDate") == today.isoformat():
        attempts = saved.get("attemptsToday", 1)
        previous_attempt = saved.get("lastAttemptAt")
        if (attempts >= 2 or not saved["unconfirmed"] or
                (previous_attempt and now - datetime.fromisoformat(previous_attempt) < timedelta(hours=6))):
            return
        funds = [fund for fund in funds if fund["ticker"] in saved["unconfirmed"]]
    groups = [list(group) for _, group in groupby(sorted(funds, key=lambda f: f["brand"]), key=lambda f: f["brand"])]
    # Vary the first product so one rate-limited request cannot starve the same funds every day.
    for group in groups:
        start = (today.toordinal() + attempts) % len(group)
        group[:] = group[start:] + group[:start]
    updated, failed = {}, []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for changed, failures in pool.map(lambda group: update_group(group, saved["funds"], today), groups):
            updated.update(changed)
            failed.extend(failures)
    saved["funds"].update(updated)
    saved.update(lastAttemptDate=today.isoformat(), lastAttemptAt=now.isoformat(timespec="seconds"),
                 attemptsToday=attempts + 1, unconfirmed=sorted(failed))
    atomic_json(path, saved)
    print(f"Verified {len(updated)}/{len(funds)} ETF manager disclosures; retained dated records for {len(failed)}.")


if __name__ == "__main__":
    main()
