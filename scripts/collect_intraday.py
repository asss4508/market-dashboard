"""Publish intraday availability without changing the legacy snapshot."""

from data_pipeline import DATA, atomic_json, read_json


def main():
    result = {
        "schemaVersion": 1,
        "status": "missing",
        "observations": {},
        "message": "코스피·코스닥 장중 값은 저장하지 않습니다. 전체 개요에서 두 지수의 TradingView 원문 차트와 ICE 원/달러 환율 5분봉 위젯을 볼 수 있습니다.",
    }
    path = DATA / "intraday-status.json"
    if read_json(path, {}) != result:
        atomic_json(path, result)
    print(result["message"])


if __name__ == "__main__":
    main()
