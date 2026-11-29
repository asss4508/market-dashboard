"""Korean sovereign 5Y CDS observations in FSC afternoon market reports."""

import re
from datetime import date, datetime
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from data_pipeline import CollectionError


LIST_URL = "https://www.fsc.go.kr/no030101"
FILE_URL = "https://www.fsc.go.kr/comm/getFile"


def reports(html, today):
    soup = BeautifulSoup(html, "html.parser", from_encoding="utf-8")
    result = {}
    for link in soup.select('.file-list a[href^="/comm/getFile?"]'):
        filename = re.fullmatch(r"(\d{6})_금융시장동향\(오후\)\.pdf", link.get_text(strip=True))
        if not filename:
            continue
        day = datetime.strptime(filename[1], "%y%m%d").date()
        item = link.find_parent("li")
        detail = item.select_one(".subject a")
        posted = date.fromisoformat(item.select_one(".day").get_text(strip=True))
        if day > posted or posted > today:
            continue
        query = parse_qs(urlsplit(link["href"]).query)
        number = query.get("upperNo", [""])[0]
        if (not number.isdigit() or urlsplit(detail["href"]).path != f"/no030101/{number}" or
                query.get("fileNo") != ["1"] or query.get("fileTy") != ["ATTACH"] or
                query.get("srvcId") != ["BBSTY1"] or day.strftime("%y.%m.%d") not in detail.get_text()):
            raise CollectionError("invalid_response", "금융위 게시일·보고서명·첨부 식별자가 일치하지 않습니다.")
        # Board is newest first, including corrected publications.
        result.setdefault(day, (posted, number))
    if not result:
        raise CollectionError("no_observations", "금융위 게시목록에서 오후 보고서를 찾지 못했습니다.")
    return result


def extract(text, report_date):
    section = re.search(r"CDS\s+Premium\(bp\)\s*\n(.*?)\n\s*Commodity", text, re.I | re.S)
    if not section or not re.search(r"CDS\(5Y\).*?전\s*영업일\s*기준", section[1]):
        raise CollectionError("invalid_response", "한국 5년 CDS의 단위·만기·관측 시점 각주를 확인하지 못했습니다.")
    lines = [line.split() for line in section[1].strip().splitlines() if line.strip()]
    header, row = lines[:2]
    if len(header) != 8 or len(row) != 9 or row[0] != "한국" or header[5] != "전일비":
        raise CollectionError("invalid_response", "금융위 CDS 표의 열 구성이 변경됐습니다.")
    days = [re.fullmatch(r"(\d{1,2})월(\d{1,2})일", cell) for cell in header[3:5]]
    if not all(days) or tuple(map(int, days[1].groups())) != (report_date.month, report_date.day):
        raise CollectionError("invalid_date", "금융위 CDS 표의 기준일이 보고서명과 일치하지 않습니다.")
    month, day = map(int, days[0].groups())
    observed = date(report_date.year - int(month > report_date.month), month, day)
    if not 1 <= (report_date - observed).days <= 14 or not re.fullmatch(r"\d+(?:\.\d+)?", row[5]):
        raise CollectionError("invalid_response", "금융위 CDS 관측일 또는 수치를 확인하지 못했습니다.")
    return observed.isoformat(), float(row[5])


def collect(dashboard, client):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    key = "kr_cds"
    samples = []
    failure = None
    try:
        listing = reports(client.get("fsc-market-reports", LIST_URL, suffix="html"), dashboard.today)
        for report_date, (posted, number) in listing.items():
            try:
                pdf = client.get(f"fsc-cds-{number}", FILE_URL, {
                    "srvcId": "BBSTY1", "upperNo": number, "fileTy": "ATTACH", "fileNo": 1,
                }, suffix="pdf")
                if not pdf.startswith(b"%PDF-"):
                    raise CollectionError("invalid_response", "금융위 첨부파일이 PDF 형식이 아닙니다.")
                observed, value = extract(PdfReader(BytesIO(pdf)).pages[0].extract_text(), report_date)
                samples.append((observed, value, posted.isoformat()))
            except CollectionError as error:
                failure = failure or error
                if error.code in {"connection_error", "timeout"}:
                    break
            except (ValueError, IndexError, PyPdfError):
                failure = failure or CollectionError("invalid_response", "금융위 PDF 표를 읽지 못했습니다.")
        if samples:
            dashboard.success(key, [(day, value) for day, value, _ in samples])
            for day, _, published in samples:
                dashboard.observations[key][day]["availableAt"] = published
    except CollectionError as error:
        failure = error
    except (AttributeError, KeyError, TypeError, ValueError):
        failure = CollectionError("invalid_response", "금융위 게시목록의 형식이 변경됐습니다.")
    if failure:
        dashboard.failure(key, failure)
