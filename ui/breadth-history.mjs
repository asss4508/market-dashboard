// 시장확산도 장기 추이: 공표 집계가 시작되기 전 구간을 종목별 종가 재계산 값으로 채운다.
export const PUBLISHED = "published";
export const REBUILT = "rebuilt";

// 재계산 파일(data/breadth-history.json)의 한 열을 [{date, value}]로 꺼낸다. 비어 있는 날은 뺀다.
export function historyPoints(history, field) {
  const at = Array.isArray(history?.columns) ? history.columns.indexOf(field) : -1;
  if (at < 1 || !Array.isArray(history?.rows)) return [];
  return history.rows.filter((row) => Number.isFinite(row[at])).map((row) => ({ date: row[0], value: row[at] }));
}

// 공개 종가로 계산한 이동평균 상회 비율(data/breadth-averages.json)에서 필요한 거래일이 채워진 창만 꺼낸다.
export function averagePoints(averages, window) {
  return (averages?.rows || []).flatMap((row) => {
    const entry = row.windows?.find((item) => item.window === window);
    return entry?.ready && Number.isFinite(entry.pct) ? [{ date: row.day, value: entry.pct }] : [];
  });
}

// 공표 값이 있는 날부터는 공표 값을, 그 이전은 재계산 값을 쓴다. 점마다 출처를 남겨 차트에서 구분한다.
export function spliceRebuilt(published, rebuilt, sources) {
  const own = (published?.points || []).filter((point) => Number.isFinite(point.value));
  const first = own[0]?.date;
  const earlier = (rebuilt || []).filter((point) => !first || point.date < first)
    .map((point) => ({ ...point, deliverySource: REBUILT }));
  return {
    ...published,
    points: [...earlier, ...own.map((point) => ({ ...point, deliverySource: PUBLISHED }))],
    deliverySources: { [PUBLISHED]: sources?.published || published?.source, [REBUILT]: sources?.rebuilt },
    rebuiltUntil: earlier.at(-1)?.date || null,
  };
}

// 거래일 n개의 단순 평균. 촘촘한 일별 비율의 장기 추세를 읽기 위해 쓴다.
export function rollingMean(points, n) {
  const result = [];
  let sum = 0;
  points.forEach((point, index) => {
    sum += point.value;
    if (index >= n) sum -= points[index - n].value;
    if (index >= n - 1) result.push({ date: point.date, value: sum / n });
  });
  return result;
}
