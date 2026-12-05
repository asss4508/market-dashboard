"""Read manager assignments from the current issuer-linked simplified prospectus."""
import re
from datetime import date
from io import BytesIO
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader


DOCUMENT_HOSTS = {
    "DS": {"d1xvk4tfh0pjmb.cloudfront.net"},
    "TIGER": {"investments.miraeasset.com", "prod.investments.miraeasset.com"},
    "MIDAS": {"midasasset.com"},
    "HANARO": {"www.hanaroetf.com"},
}


def parse(text, fund, today):
    title = "".join(text[:500].split())
    if "간이투자설명서" not in title or "".join(fund["name"].split()) + "증권상장지수투자신탁" not in title:
        raise ValueError("prospectus title mismatch")
    brand = fund["brand"]
    header = re.search(r"성명\s+생년\s+직위", text)
    if not header:
        raise ValueError("manager table missing")
    start = header.start()
    end = re.search(r"\(?주\s*1\)\s*['‘“]", text[start:])
    if not end:
        raise ValueError("incomplete manager table")
    body = text[start:start + end.start()]
    by_role = {"책임": [], "부책임": []}
    role = None
    if brand == "DS":
        if not re.search(r"\(1\)\s*책임운용전문인력", text[max(0, start - 400):start]):
            raise ValueError("lead section missing")
        role = "책임"
    for line in body.splitlines():
        if brand == "DS" and re.search(r"\(2\)\s*부책임운용전문인력", line):
            role = "부책임"
            continue
        if not re.search(r"\b(?:19|20)\d{2}\b", line):
            continue
        row = re.search(r"([가-힣]{2,5})\s+(?:19|20)\d{2}\s+\(?(부?책임)?", line)
        if not row:
            raise ValueError("unrecognized manager row")
        label = role if brand == "DS" else row.group(2)
        if label not in by_role or any(row.group(1) in names for names in by_role.values()):
            raise ValueError("unrecognized manager row")
        by_role[label].append(row.group(1))
    if not by_role["책임"] or (brand == "DS" and not by_role["부책임"]):
        raise ValueError("manager section incomplete")
    deputy = by_role["부책임"] or None
    if "부책임운용전문인력을지정하지않았" in "".join(text[start:start + end.end() + 600].split()):
        if deputy:
            raise ValueError("conflicting deputy disclosure")
        deputy = []
    if brand == "MIDAS":
        stamp = re.search(r"\[(20\d{2})\.(\d{1,2})\.(\d{1,2})\s*기준\]", text[max(0, start - 350):start])
    elif brand == "HANARO":
        stamp = re.search(r"\(['’`]?([0-9]{2})\.(\d{1,2})\.(\d{1,2})\s*기준\)", text[start:start + end.end() + 600])
    else:
        stamp = re.search(r"작성기준일\s*:\s*(20\d\d)[.년]\s*(\d{1,2})[.월]\s*(\d{1,2})", text[:500])
    if not stamp:
        raise ValueError("manager disclosure date missing")
    year, month, day = map(int, stamp.groups())
    as_of = date(year if year >= 2000 else year + 2000, month, day)
    if as_of > today:
        raise ValueError("future manager disclosure")
    return {"lead": by_role["책임"], "deputy": deputy, "asOf": as_of.isoformat()}


def fetch(fund, session, today):
    brand = fund["brand"]
    if brand not in DOCUMENT_HOSTS:
        raise ValueError("unsupported issuer")
    page = session.get(fund["sourceUrl"], timeout=(5, 20))
    page.raise_for_status()
    soup = BeautifulSoup(page.content, "html.parser", from_encoding="utf-8")
    urls = {urljoin(page.url, a["href"]) for a in soup.select("a[href]")
            if "".join(a.stripped_strings).replace(" ", "") == "간이투자설명서"}
    if len(urls) != 1:
        raise ValueError("unique current simplified prospectus unavailable")
    url = urls.pop()
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in DOCUMENT_HOSTS[brand] or not parsed.path.lower().endswith(".pdf"):
        raise ValueError("unexpected issuer prospectus link")
    pdf = session.get(url, timeout=(5, 30))
    pdf.raise_for_status()
    if not pdf.content.startswith(b"%PDF-") or len(pdf.content) > 20_000_000:
        raise ValueError("unexpected prospectus document")
    reader = PdfReader(BytesIO(pdf.content))
    text = "\n".join(p.extract_text(extraction_mode="layout") for p in reader.pages[:4])
    return {**parse(text, fund, today), "url": url}
