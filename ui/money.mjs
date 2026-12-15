// 월별 통화·물가 지표를 전년동월비로 바꾸는 계산. 화면과 분리해 테스트한다.
const DAY = /^\d{4}-\d{2}-\d{2}$/;

// 해당 월의 달력상 말일. 월별 계열끼리 같은 x 위치에 놓이도록 날짜를 통일한다.
export function monthEndDate(month) {
  const [year, value] = month.split("-").map(Number);
  return new Date(Date.UTC(year, value, 0)).toISOString().slice(0, 10);
}

// 같은 달의 전년 값과 비교한 증가율(%). 전년 같은 달이 없거나 0 이하이면 그 달은 비운다.
export function yearOverYear(points) {
  const byMonth = new Map();
  for (const point of points || []) {
    if (Number.isFinite(point?.value) && DAY.test(point?.date || "")) byMonth.set(point.date.slice(0, 7), point.value);
  }
  const growth = [];
  for (const [month, value] of byMonth) {
    const prior = byMonth.get(String(Number(month.slice(0, 4)) - 1) + month.slice(4));
    if (prior > 0) growth.push({ date: monthEndDate(month), value: (value / prior - 1) * 100 });
  }
  return growth.sort((a, b) => a.date.localeCompare(b.date));
}
