export const byId = (id) => document.getElementById(id);
export const valid = Number.isFinite;

export function create(tag, attrs = {}, ...content) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === "className") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "checked") node.checked = value;
    else if (key === "disabled") node.disabled = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const item of content.flat()) {
    if (item != null && item !== false) node.append(item);
  }
  return node;
}

export function sourceLink(label, url) {
  if (!url || !/^https?:\/\//i.test(url)) return create("span", { text: label });
  return create("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: label });
}

export const timeZone = "Asia/Seoul";
const localDateTime = new Intl.DateTimeFormat("ko-KR", {
  timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hour12: false,
});

export function timestamp(value) {
  if (!value || !valid(Date.parse(value))) return "N/A";
  return localDateTime.format(new Date(value));
}

const numberFormatters = [0, 1, 2, 3, 4].map((digits) => new Intl.NumberFormat("ko-KR", {
  maximumFractionDigits: digits,
}));

export function format(value, digits = 2) {
  return valid(value) ? numberFormatters[digits].format(value) : "N/A";
}

export function quantity(value, unit = "", digits = 2) {
  if (!valid(value)) return "N/A";
  return format(value, digits) + (unit ? (unit === "%" || unit === "%p" ? "" : " ") + unit : "");
}

export function signed(value, unit = "", digits = 2) {
  if (!valid(value)) return "N/A";
  return (value > 0 ? "+" : "") + quantity(value, unit, digits);
}

export function direction(value) {
  if (value > 0) return "up";
  if (value < 0) return "down";
  return "flat";
}

export const STATUS = {
  current: "최근 관측", delayed: "지연", missing: "미확보", closed: "휴장",
  partial: "비교 대기", error: "수집 오류", ready: "비교 가능", available: "비교 가능",
};

export function badge(status, label = STATUS[status] || status) {
  return create("span", { text: label, className: "pill " + status });
}

export const DAY = 86_400_000;
export const toDay = (str) => Math.round(Date.parse(str) / DAY);
export const dateString = (day) => new Date(day * DAY).toISOString().slice(0, 10);
export const koreaDate = () => new Intl.DateTimeFormat("sv-SE", { timeZone }).format(new Date());

export function downloadCsv(filename, rows) {
  const csv = rows.map((row) => row.map((value) => {
    if (value == null) return "";
    if (typeof value === "number") return valid(value) ? String(value) : "";
    const input = String(value);
    const safe = /^[=+\-@\t\r]/.test(input) ? "'" + input : input;
    return '"' + safe.replaceAll('"', '""') + '"';
  }).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
  const link = create("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function table(headers, rows, options = {}) {
  const label = options.label ?? "데이터 표";
  const header = create("thead", {}, create("tr", {}, headers.map((title, i) =>
    create("th", { scope: "col", className: options.numeric?.includes(i) ? "num" : "", text: title })
  )));
  // stack: 좁은 화면에서 행을 카드로 펼친다. wide 열은 카드 전체 폭, hideMobile 열은 숨긴다.
  const cellClass = (i) => [options.numeric?.includes(i) && "num", options.wide?.includes(i) && "wide", options.pair?.includes(i) && "pair",
    options.hideMobile?.includes(i) && "hide-mobile"].filter(Boolean).join(" ");
  const body = create("tbody", {}, rows.map((row) => create("tr", {},
    row.map((value, i) => create("td", { className: cellClass(i), "data-label": options.stack ? headers[i] : null }, value))
  )));
  const grid = create("table", { "aria-label": label, className: [options.stack && "stack-table", options.stickyFirst && "sticky-first"].filter(Boolean).join(" ") || null }, header, body);
  return create("div", { className: "table-scroll" + (options.className ? " " + options.className : ""), tabindex: "0" }, grid);
}

const SVG = "http://www.w3.org/2000/svg";
// 타일용 미니 추세선. 처음과 끝 값의 방향으로 색을 정한다.
export function sparkline(points, width = 72, height = 26) {
  const values = (points || []).map((point) => point.value).filter(valid);
  if (values.length < 2) return null;
  const min = Math.min(...values), max = Math.max(...values);
  const span = max - min || 1;
  const coords = values.map((value, i) =>
    (i / (values.length - 1) * width).toFixed(1) + "," + (height - 2 - (value - min) / span * (height - 4)).toFixed(1));
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  svg.setAttribute("class", "sparkline " + direction(values.at(-1) - values[0]));
  svg.setAttribute("aria-hidden", "true");
  const line = document.createElementNS(SVG, "polyline");
  line.setAttribute("points", coords.join(" "));
  svg.append(line);
  return svg;
}

export function cardHeading(title, subtitle) {
  return create("div", { className: "card-head" },
    create("div", {}, create("h3", { text: title }), subtitle && create("p", { className: "meta", text: subtitle })));
}

export function empty(message) {
  return create("div", { className: "empty-state", text: message });
}
