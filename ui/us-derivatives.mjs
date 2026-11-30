import { badge, cardHeading, create, empty, quantity, sourceLink, table, timestamp, valid } from "./dom.mjs";

const markets = {
  spx_options: { label: "S&P 500 지수옵션", source: "Cboe", frequency: "거래일별" },
  sp500_futures: { label: "E-mini S&P 500 선물", source: "CFTC", frequency: "주간" },
  nasdaq100_futures: { label: "E-mini 나스닥 100 선물", source: "CFTC", frequency: "주간" },
};
const positions = [["assetManagerNet", "자산운용사"], ["leveragedNet", "레버리지 펀드"], ["dealerNet", "딜러"]];

export function usBounds(data) {
  const rows = Object.values(data?.series || {}).map(series => series.points).filter(points => points?.length);
  return rows.length ? {
    from: rows.map(points => points[0].date).sort()[0],
    to: rows.map(points => points.at(-1).date).sort().at(-1),
  } : null;
}

function lines(market, entry, fields, unit) {
  return fields.map(([key, label], i) => ({
    id: market + "-" + key, label, color: i + 1, unit, frequency: entry?.frequency,
    source: { name: markets[market].source, url: entry?.sourceUrl },
    points: (entry?.points || []).filter(p => valid(p[key])).map(p => ({ date: p.date, value: p[key] })),
  }));
}

function snapshotCard(id, entry) {
  const info = markets[id];
  const options = id === "spx_options";
  const point = entry?.points?.at(-1);
  const sourceStatus = !point ? badge("missing", "자료 없음") :
    entry?.status === "cached" && badge("delayed", "보관 자료");
  return create("article", { className: "card card-pad span-4" },
    create("div", { className: "tile-top" }, create("h3", { text: info.label }), sourceStatus),
    create("p", { className: "meta", text: options ? "풋/콜 거래량 비율" : "미결제약정" }),
    create("p", { className: "tile-value", text: quantity(options ? point?.volumeRatio : point?.openInterest, options ? "배" : "계약", options ? 2 : 0) }),
    create("p", { className: "meta", text: (point?.date || "기준일 미확인") + " · " + info.frequency +
      (options && point?.scope ? " · " + point.scope : "") }));
}

export function renderUsDerivatives(data, error, chart, retry) {
  if (!data) {
    const button = create("button", { type: "button", className: "button", text: "다시 조회" });
    button.onclick = retry;
    return create("article", { className: "card card-pad span-12" }, empty(error || "미국 선물·옵션 자료를 불러오지 못했습니다."), button);
  }
  const series = data.series;
  function seriesChart(id, key, title, fields, unit, subtitle) {
    return chart({ key: "us-" + id + "-" + key, title, subtitle, allowIndexed: false,
      lines: lines(id, series[id], fields, unit) });
  }
  const status = Object.entries(markets).map(([id, info]) => {
    const entry = series[id];
    const label = { current: "조회 성공", cached: "보관 자료", unavailable: "미확보" }[entry?.status] || "미확보";
    return [info.label, info.frequency, entry?.asOf || "—", timestamp(entry?.checkedAt), label, sourceLink(info.source, entry?.sourceUrl)];
  });
  return [
    error && create("p", { className: "notice span-12", text: error + " 마지막으로 읽은 자료를 표시합니다." }),
    ...Object.keys(markets).map(id => snapshotCard(id, series[id])),
    seriesChart("spx_options", "volume", "S&P 500 옵션 거래량", [["callVolume", "콜"], ["putVolume", "풋"]], "계약",
      "해당 거래일에 체결된 옵션 계약 수"),
    seriesChart("spx_options", "oi", "S&P 500 옵션 미결제약정", [["callOi", "콜"], ["putOi", "풋"]], "계약",
      "거래소 일별 통계에 기재된 미결제 계약 수"),
    seriesChart("spx_options", "pcr", "S&P 500 옵션 풋/콜 비율", [["volumeRatio", "거래량 기준"], ["oiRatio", "미결제약정 기준"]], "배",
      "1배를 넘으면 해당 기준에서 풋 계약 수가 콜보다 많습니다."),
    chart({ key: "us-index-futures-oi", title: "미국 지수선물 미결제약정", subtitle: "CFTC 주간 보고서 · 선물 전용 계약 수",
      lines: ["sp500_futures", "nasdaq100_futures"].flatMap((id, i) =>
        lines(id, series[id], [["openInterest", markets[id].label]], "계약").map(line => ({ ...line, color: i + 1 }))) }),
    ...["sp500_futures", "nasdaq100_futures"].map(id =>
      seriesChart(id, "position", markets[id].label + " 순포지션", positions, "계약", "주체별 매수 계약 수 − 매도 계약 수 · 음수는 순매도")),
    create("article", { className: "card span-12" }, cardHeading("원천 공표와 수집 시각",
      "매시 17분(한국시간) 원천 조회 예정. Cboe의 S&P 500 옵션은 공표일에 따라 SPX·SPXW 또는 SPXO까지 합산합니다. 나스닥 100은 CFTC 주간 선물 포지션을 제공합니다."),
      table(["상품", "공표 주기", "관측 기준일", "마지막 조회 (한국)", "조회 결과", "공식 출처"], status, { label: "미국 파생상품별 공표와 수집 시각" })),
  ];
}
