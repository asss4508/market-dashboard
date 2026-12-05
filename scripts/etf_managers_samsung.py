"""Read named portfolio-manager roles from Samsung's current ETF prospectus."""
import re
from datetime import date
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from pypdf import PdfReader


ISSUERS = {
    "KoAct": ("www.samsungactive.co.kr", "product/etf"),
    "KODEX": ("www.samsungfund.com", "kodex/product"),
}
ROW = re.compile(r"([가-힣]{2,5})\s+(?:19|20)\d{2}\s+(부?책임)\s*\([^()\n]+\)")


def parse(text, fund_name, today):
    first_lines = "".join(text[:500].split()).casefold()
    if "간이투자설명서" not in first_lines or not fund_name or (
        "".join(fund_name.split()).casefold() + "증권상장지수투자신탁" not in first_lines
    ):
        raise ValueError("prospectus product title mismatch")
    dates = re.findall(r"효력발생일\s+(20\d{2})\.\s*(\d{1,2})\.\s*(\d{1,2})\b", text)
    if len(set(dates)) != 1:
        raise ValueError("ambiguous effective date")
    effective = date(*map(int, dates[0]))
    if effective > today:
        raise ValueError("prospectus not yet effective")
    header = re.search(r"성명\s+생년\s+직위", text)
    if not header:
        raise ValueError("manager table header missing")
    table = text[header.end():]
    end = re.search(r"-\s*(?:상기인|['‘]?책임운용전문인력)", table)
    if not end:
        raise ValueError("unrecognized manager table boundary")
    table = table[:end.start()]
    people = {"책임": [], "부책임": []}
    for line in table.splitlines():
        if not re.search(r"\b(?:19|20)\d{2}\b|책임", line):
            continue
        row = ROW.search(line)
        if not row or len(ROW.findall(line)) != 1:
            raise ValueError("unrecognized manager row")
        name, role = row.groups()
        if name in people["책임"] or name in people["부책임"]:
            raise ValueError("duplicate manager assignment")
        people[role].append(name)
    if not people["책임"]:
        raise ValueError("responsible manager missing")
    return {"lead": people["책임"], "deputy": people["부책임"] or None, "asOf": effective.isoformat()}


def fetch(fund, session, today):
    host, api = ISSUERS[fund["brand"]]
    product_key = fund.get("productKey")
    if not product_key:
        url = urlsplit(fund["sourceUrl"])
        ids = parse_qs(url.query).get("id", [])
        if url.hostname != host or len(ids) != 1:
            raise ValueError("invalid ETF source URL")
        product_key = ids[0]
    if not re.fullmatch(r"2ETF[A-Z0-9]{2}", product_key):
        raise ValueError("invalid Samsung ETF identifier")
    origin = "https://" + host
    response = session.get(f"{origin}/api/v1/{api}/{product_key}.do", timeout=(5, 20))
    response.raise_for_status()
    product = response.json()["info"]["product"]
    if (product["stkTicker"] != fund["ticker"] or product["fId"] != product_key
            or product["coreT"] != f"/upload/core/{product_key}-Aa.pdf"):
        raise ValueError("prospectus identifier mismatch")
    source = origin + product["coreT"]
    document = session.get(source, timeout=(5, 30))
    document.raise_for_status()
    if not document.content.startswith(b"%PDF-"):
        raise ValueError("prospectus response is not a PDF")
    reader = PdfReader(BytesIO(document.content))
    text = "\n".join(p.extract_text(extraction_mode="layout") for p in reader.pages[:7])
    return {**parse(text, fund["name"], today), "url": source}
