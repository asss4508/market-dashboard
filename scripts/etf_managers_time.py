"""Read the named manager rows from the current TIME ETF simplified prospectus."""

from datetime import date
from html import unescape
from io import BytesIO
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader


def parse_prospectus(text, name, today):
    title = "".join(unescape(text.splitlines()[0]).split())
    expected = "".join(name.split()) + "증권상장지수투자신탁"
    if expected not in title or "간이투자설명서" not in "".join(text[:450].split()):
        raise ValueError("TIME prospectus product mismatch")
    dates = re.findall(r"효력\s*발생일\s+(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", text)
    if len(set(dates)) != 1:
        raise ValueError("TIME effective date is ambiguous")
    effective = date(*map(int, dates[0]))
    if effective > today:
        raise ValueError("TIME prospectus is not effective yet")
    header = re.search(r"성명\s+생년\s+직위", text)
    if not header:
        raise ValueError("TIME personnel table not found")
    table, note, _ = text[header.end():].partition("(주1)")
    if not note:
        raise ValueError("incomplete TIME personnel table")
    # The PDF lays each role above a name. Some revisions put the birth year
    # beside the role, others beside the name. Ignore the left-column heading.
    table = re.sub(r"(?m)^\s*(?:운용전문|인력)(?=\s)", "", table)
    parts = re.split(r"(?m)^[ \t]*(부책임|책임)(?=[ \t\r\n]|$)", table)
    years = re.findall(r"\b(?:19|20)\d{2}\b", table)
    if len(parts) < 3 or len(years) != len(parts) // 2:
        raise ValueError("unexpected TIME personnel rows")
    managers = {"lead": [], "deputy": []}
    for role, block in zip(parts[1::2], parts[2::2]):
        if len(re.findall(r"\b(?:19|20)\d{2}\b", block)) != 1:
            raise ValueError("ambiguous TIME personnel row")
        names = re.findall(r"(?m)^[ \t]*([가-힣]{2,5})(?=[ \t]+(?:19|20)\d{2}\b|[ \t]*$)", block)
        if len(names) != 1 or any(names[0] in group for group in managers.values()):
            raise ValueError("ambiguous TIME manager name")
        managers["lead" if role == "책임" else "deputy"].append(names[0])
    if not managers["lead"]:
        raise ValueError("missing TIME lead manager")
    return {"lead": managers["lead"], "deputy": managers["deputy"] or None, "asOf": effective.isoformat()}


def fetch(fund, session, today):
    page_url = fund["sourceUrl"]
    if not re.fullmatch(r"https://timeetf\.co\.kr/m11_view\.php\?idx=\d+", page_url):
        raise ValueError("unknown TIME product link")
    response = session.get(page_url, timeout=(5, 20))
    response.raise_for_status()
    page = BeautifulSoup(response.content, "html.parser")
    urls = {urljoin(page_url, a["href"]) for a in page.select("a[href]")
            if "".join(a.stripped_strings).strip() == "간이투자설명서"}
    if len(urls) != 1:
        raise ValueError("missing or ambiguous TIME prospectus link")
    url = urls.pop()
    u = urlsplit(url)
    if (u.scheme, u.netloc, u.path) != ("https", "timeetf.co.kr", "/board/download.php"):
        raise ValueError("unknown TIME prospectus origin")
    response = session.get(url, timeout=(5, 25))
    response.raise_for_status()
    content = response.content.lstrip()
    if not content.startswith(b"%PDF-"):
        raise ValueError("invalid TIME prospectus response")
    reader = PdfReader(BytesIO(content))
    text = "\n".join(p.extract_text(extraction_mode="layout") for p in reader.pages[:6])
    return {**parse_prospectus(text, fund["name"], today), "url": url}
