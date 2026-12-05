const decimals = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function etfPercent(value, unit = "%", showSign = false) {
  if (!Number.isFinite(value)) return "N/A";
  const sign = showSign && value > 0 ? "+" : "";
  return sign + decimals.format(value) + unit;
}
