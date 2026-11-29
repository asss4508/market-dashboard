import { koreaDate, toDay, valid } from "./dom.mjs";

export const freshnessLabels = {
  current: "공표 범위 내", delayed: "갱신 지연", archive: "보관 자료", missing: "자료 없음", error: "수집 오류",
};

export function seriesFreshness(line, today = koreaDate()) {
  let date = null;
  for (const point of line?.points || []) {
    if (valid(point.value) && /^\d{4}-\d\d-\d\d$/.test(point.date) && (!date || point.date > date)) date = point.date;
  }
  const limit = line?.expectedLagDays;
  const age = date ? toDay(today) - toDay(date) : null;
  const stale = date && valid(limit) && age > limit;
  let code = "current";
  if (line?.error || (date && age < 0)) code = "error";
  else if (!date) code = "missing";
  else if (!line.lastAttemptAt) code = "archive";
  else if (stale || line.status === "delayed") code = "delayed";
  const badgeCode = code === "archive" ? "delayed" : code;
  return { code, badgeCode, label: freshnessLabels[code], date, age, limit };
}
