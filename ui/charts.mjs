import { byId, create, dateString, downloadCsv, empty, format, quantity, sourceLink, toDay, valid } from "./dom.mjs";

import { observationSource } from "./market.mjs";

const colors = () => getComputedStyle(document.documentElement);
const instances = new Set();
const rangeViews = new Set();
const chartPreferences = new Map();
let sharedDay = null;
let drag = null;
let plannedDraw = null;

function preferences(key, series) {
  if (!chartPreferences.has(key)) {
    chartPreferences.set(key, {
      hidden: new Set(series.filter((line) => line.hidden).map((line) => line.id)),
      overlays: new Set(),
      technicalOpen: false,
      brush: false,
      zoomActive: false,
    });
  }
  return chartPreferences.get(key);
}

function resetPointer() {
  sharedDay = null;
  drag = null;
}

export function destroyPlots(container) {
  for (const view of rangeViews) {
    if (container.contains(view.card)) rangeViews.delete(view);
  }
  for (const plot of instances) {
    if (container.contains(plot.chart.canvas)) {
      if (drag?.plot === plot) resetPointer();
      plot.chart.destroy();
      instances.delete(plot);
    }
  }
}

function formatReadout(plot) {
  if (sharedDay === null || sharedDay < plot.chart.scales.x.min || sharedDay > plot.chart.scales.x.max) {
    plot.readout.textContent = " ";
    return;
  }
  const values = plot.chart.data.datasets.flatMap((line, i) => {
    if (!plot.chart.isDatasetVisible(i)) return [];
    const point = line.points.get(sharedDay);
    const delivery = line.deliveryNames?.get(sharedDay);
    return point == null ? [] : [line.label + " " + quantity(point, line.displayUnit, line.digits) + (delivery ? " · " + delivery : "")];
  });
  plot.readout.textContent = dateString(sharedDay) + " · " + (values.join("  /  ") || "해당 날짜 관측 없음");
}

const crosshair = {
  id: "sharedDate",
  afterDraw(chart) {
    const area = chart.chartArea;
    const scale = chart.scales.x;
    if (!area || !scale) return;
    const ctx = chart.ctx;
    ctx.save();
    ctx.beginPath();
    ctx.rect(area.left, area.top, area.width, area.height);
    ctx.clip();
    if (drag?.plot.chart === chart) {
      const left = scale.getPixelForValue(Math.min(drag.start, drag.end));
      const right = scale.getPixelForValue(Math.max(drag.start, drag.end));
      ctx.globalAlpha = 0.2;
      ctx.fillStyle = colors().getPropertyValue("--accent");
      ctx.fillRect(left, area.top, right - left, area.height);
      ctx.globalAlpha = 1;
    }
    if (sharedDay !== null && sharedDay >= scale.min && sharedDay <= scale.max) {
      const x = scale.getPixelForValue(sharedDay);
      ctx.strokeStyle = colors().getPropertyValue("--subtle");
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(x, area.top);
      ctx.lineTo(x, area.bottom);
      ctx.stroke();
      chart.data.datasets.forEach((dataset, index) => {
        const value = dataset.points.get(sharedDay);
        if (!chart.isDatasetVisible(index) || !valid(value)) return;
        const y = chart.scales.y.getPixelForValue(value);
        ctx.fillStyle = dataset.borderColor;
        ctx.beginPath();
        ctx.arc(x, y, 3, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    ctx.restore();
  },
};

function redraw() {
  if (plannedDraw !== null) return;
  plannedDraw = requestAnimationFrame(() => {
    plannedDraw = null;
    for (const plot of instances) {
      plot.chart.draw();
      formatReadout(plot);
    }
  });
}

function closestDay(days, target) {
  if (!days.length) return null;
  let left = 0;
  let right = days.length - 1;
  while (left < right) {
    const middle = Math.floor((left + right) / 2);
    if (days[middle] < target) left = middle + 1;
    else right = middle;
  }
  return left > 0 && target - days[left - 1] < days[left] - target ? days[left - 1] : days[left];
}

function pointerDay(chart, event) {
  const rect = chart.canvas.getBoundingClientRect();
  const pos = (event.clientX - rect.left) * chart.width / rect.width;
  const x = Math.max(chart.chartArea.left, Math.min(chart.chartArea.right, pos));
  return chart.scales.x.getValueForPixel(x);
}

function zoomRange(plot, from, to) {
  const [minimum, maximum] = plot.bounds;
  const span = Math.min(maximum - minimum, Math.max(2, to - from));
  let start = Math.max(minimum, Math.min(maximum - span, from));
  if (plot.allDays.length && !plot.allDays.some((day) => day >= Math.round(start) && day <= Math.round(start + span))) {
    const nearest = closestDay(plot.allDays, start + span / 2);
    start = Math.max(minimum, Math.min(maximum - span, nearest - span / 2));
  }
  const range = { from: dateString(Math.round(start)), to: dateString(Math.round(start + span)) };
  const current = plot.view.range;
  if (range.from === current.from && range.to === current.to) return false;
  for (const target of [...rangeViews]) {
    if (rangeViews.has(target) && target.card.isConnected) target.setRange(range);
  }
  plot.onZoom?.(range.from, range.to, { interactive: true });
  redraw();
  return true;
}

function zoomAt(plot, anchor, factor) {
  const scale = plot.chart.scales.x;
  if (factor > 1 && scale.min <= plot.bounds[0] && scale.max >= plot.bounds[1]) return false;
  const span = scale.max - scale.min;
  const ratio = span ? (anchor - scale.min) / span : 0.5;
  const next = Math.max(2, span * factor);
  return zoomRange(plot, anchor - next * ratio, anchor + next * (1 - ratio));
}

function latestWindow(plot) {
  const end = plot.bounds[1];
  const width = toDay(plot.view.range.to) - toDay(plot.view.range.from);
  return zoomRange(plot, end - width, end);
}

function wirePlot(plot, onZoom) {
  const canvas = plot.chart.canvas;
  const touches = new Map();
  let pinch = null;
  let pan = null;
  let panFrame = null;
  function stopPan() {
    pan = null;
    if (panFrame !== null) cancelAnimationFrame(panFrame);
    panFrame = null;
    canvas.classList.remove("panning");
  }
  function movePan(clientX) {
    if (!pan || Math.abs(clientX - pan.x) < 3 && !pan.moved) return;
    pan.moved = true;
    const shift = Math.round((pan.x - clientX) * pan.daysPerPixel);
    zoomRange(plot, pan.from + shift, pan.to + shift);
  }
  const touchPair = () => [...touches.values()].slice(0, 2);
  const startPinch = () => {
    if (touches.size !== 2) return;
    const [a, b] = touchPair();
    const distance = Math.hypot(b.x - a.x, b.y - a.y);
    const scale = plot.chart.scales.x;
    const anchor = pointerDay(plot.chart, { clientX: (a.x + b.x) / 2 });
    pinch = { distance, anchor, from: scale.min, to: scale.max };
    drag = null;
    stopPan();
  };
  canvas.addEventListener("pointermove", (event) => {
    plot.readout.setAttribute("aria-live", "off");
    if (touches.has(event.pointerId)) {
      touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pinch && touches.size === 2) {
        const [a, b] = touchPair();
        const distance = Math.hypot(b.x - a.x, b.y - a.y);
        if (distance > 0 && pinch.distance > 0) {
          const factor = pinch.distance / distance;
          zoomRange(plot, pinch.anchor - (pinch.anchor - pinch.from) * factor,
            pinch.anchor + (pinch.to - pinch.anchor) * factor);
        }
        return;
      }
    }
    if (pan?.id === event.pointerId) {
      pan.lastX = event.clientX;
      if (panFrame === null) panFrame = requestAnimationFrame(() => {
        panFrame = null;
        if (pan && canvas.isConnected) movePan(pan.lastX);
      });
      return;
    }
    const raw = pointerDay(plot.chart, event);
    if (drag?.plot === plot) drag.end = raw;
    sharedDay = closestDay(plot.days, raw);
    redraw();
  });
  canvas.addEventListener("pointerleave", () => {
    if (drag || pan) return;
    sharedDay = null;
    redraw();
  });
  canvas.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "touch" && onZoom && plot.state.zoomActive) {
      touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
      canvas.setPointerCapture(event.pointerId);
      startPinch();
      if (touches.size >= 2) return;
    }
    if (event.pointerType === "touch" && !plot.state.zoomActive) return;
    if (onZoom && event.pointerType !== "touch" && event.button === 0) plot.setZoomActive(true);
    if (!onZoom || event.button !== 0) return;
    if (!plot.state.brush) {
      const [min, max] = plot.bounds;
      const from = Math.max(min, toDay(plot.view.range.from));
      const to = Math.min(max, toDay(plot.view.range.to));
      const width = plot.chart.chartArea.width * canvas.getBoundingClientRect().width / plot.chart.width;
      if (width <= 0 || from === min && to === max) return;
      pan = { id: event.pointerId, x: event.clientX, from, to, daysPerPixel: (to - from) / width, moved: false };
      sharedDay = null;
      canvas.classList.add("panning");
      canvas.setPointerCapture(event.pointerId);
      redraw();
      return;
    }
    const raw = pointerDay(plot.chart, event);
    drag = { plot, start: raw, end: raw };
    canvas.setPointerCapture(event.pointerId);
    redraw();
  });
  canvas.addEventListener("pointerup", (event) => {
    touches.delete(event.pointerId);
    if (touches.size < 2) pinch = null;
    if (pan?.id === event.pointerId) {
      movePan(event.clientX);
      stopPan();
      return;
    }
    if (drag?.plot !== plot) return;
    const { start } = drag;
    const end = pointerDay(plot.chart, event);
    resetPointer();
    if (Math.abs(end - start) >= 2) zoomRange(plot, Math.min(start, end), Math.max(start, end));
    redraw();
  });
  canvas.addEventListener("pointercancel", () => {
    stopPan();
    touches.clear();
    pinch = null;
    resetPointer();
    redraw();
  });
  canvas.addEventListener("lostpointercapture", (event) => {
    if (pan?.id === event.pointerId) stopPan();
  });
  canvas.addEventListener("wheel", (event) => {
    if (!onZoom || !plot.state.zoomActive || !event.deltaY || !plot.days.length) return;
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.clientHeight : 1;
    const delta = Math.max(-240, Math.min(240, event.deltaY * unit));
    event.preventDefault();
    zoomAt(plot, pointerDay(plot.chart, event), Math.exp(delta * 0.0025));
  }, { passive: false });
  canvas.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      stopPan();
      plot.setZoomActive(false);
      resetPointer();
      redraw();
      return;
    }
    if (onZoom && ["+", "=", "-", "_", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      plot.setZoomActive(true);
      const scale = plot.chart.scales.x;
      const anchor = sharedDay !== null && sharedDay >= scale.min && sharedDay <= scale.max
        ? sharedDay : (scale.min + scale.max) / 2;
      if (event.key === "Home") zoomRange(plot, ...plot.bounds);
      else if (event.key === "End") latestWindow(plot);
      else zoomAt(plot, anchor, event.key === "+" || event.key === "=" ? 0.75 : 1 / 0.75);
      return;
    }
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    plot.readout.setAttribute("aria-live", "polite");
    const nearest = closestDay(plot.days, sharedDay ?? plot.days.at(-1));
    const index = plot.days.indexOf(nearest);
    const move = event.key === "ArrowLeft" ? -1 : 1;
    sharedDay = plot.days[Math.max(0, Math.min(plot.days.length - 1, index + move))];
    redraw();
  });
  canvas.addEventListener("blur", (event) => {
    if (event.relatedTarget !== plot.buttonZoom) plot.setZoomActive(false);
    sharedDay = null;
    redraw();
  });
}

function displayData(lines, dateRange, opts) {
  const visibleLines = lines.filter((line) => !line.overlay && !opts.state.hidden.has(line.id));
  const observations = opts.indexed ? visibleLines.map((line) => line.points.filter((p) =>
    p.date >= dateRange.from && p.date <= dateRange.to && valid(p.value))).filter((points) => points.length) : [];
  const positiveDates = observations.map((points) => new Set(points.filter((p) => p.value > 0).map((p) => p.date)));
  const indexDate = observations.length && observations.every((points) => points[0].value > 0)
    ? [...positiveDates[0]].find((date) => positiveDates.every((dates) => dates.has(date))) : null;
  const indexedFrom = indexDate || dateRange.from;

  const normalizedById = new Map();
  const pointsById = new Map();
  for (const line of lines) {
    let points = line.points.filter((point) => point.date >= indexedFrom && point.date <= dateRange.to);
    if (line.cumulative) {
      let total = 0;
      points = points.map((point) => {
        if (!valid(point.value)) return point;
        total += point.value;
        return { ...point, value: total };
      });
    }
    pointsById.set(line.id, points);
    if (!indexDate) continue;
    const base = points.find((point) => valid(point.value))?.value;
    if (base > 0) normalizedById.set(line.id, base);
  }

  const datesByFrequency = new Map();
  for (const line of lines) {
    const key = line.frequency || "daily";
    if (opts.state.hidden.has(line.id)) continue;
    if (!datesByFrequency.has(key)) datesByFrequency.set(key, new Set());
    for (const point of pointsById.get(line.id)) {
      datesByFrequency.get(key).add(toDay(point.date));
    }
  }

  return lines.map((line, index) => {
    const base = normalizedById.get(line.baseId || line.id);
    const raw = pointsById.get(line.id);
    const byDate = new Map(raw.map((point) => [toDay(point.date), valid(point.value) ? point.value : null]));
    const grid = datesByFrequency.get(line.frequency || "daily") || new Set();
    const days = [...new Set([...byDate.keys(), ...grid])].sort((a, b) => a - b);
    const points = new Map(days.map((day) => {
      const value = byDate.get(day);
      return [day, valid(value) ? (base ? value / base * 100 : value) : null];
    }));
    const lineColor = colors().getPropertyValue("--series-" + (line.color || index % 8 + 1)).trim();
    const displayUnit = base ? "지수" : line.unit;
    return {
      id: line.id,
      label: line.label,
      frequency: line.frequency,
      source: observationSource(line, raw.findLast((p) => valid(p.value)) || null),
      deliveryNames: line.deliverySources && new Map(raw.map(p => [toDay(p.date), observationSource(line, p)?.name])),
      priorDate: !raw.some((p) => valid(p.value)) ? line.points.findLast((p) => p.date < dateRange.from && valid(p.value))?.date : null,
      cumulative: line.cumulative,
      indexDate: base ? indexDate : null,
      displayUnit,
      digits: base ? 2 : line.digits ?? 2,
      raw,
      points,
      data: [...points].map(([x, y]) => ({ x, y })),
      hidden: opts.state.hidden.has(line.id),
      // emphasis: 맨 위에 굵게(평균선 등), muted: 가늘고 옅게(그 아래 일별 값).
      borderColor: line.muted ? lineColor + "80" : lineColor,
      backgroundColor: lineColor,
      borderDash: line.overlay ? [5, 4] : [],
      borderWidth: line.overlay ? 1.2 : line.emphasis ? 2.4 : line.muted ? 1 : 1.7,
      order: line.emphasis ? -1 : 0,
      pointRadius: raw.filter((point) => valid(point.value)).length === 1 ? 3 : 0,
      spanGaps: false,
      fill: !line.overlay && opts.hero && index === 0 ? { target: "start", above: lineColor + "20" } : false,
    };
  });
}

function plotOptions(view, dataset) {
  const tokens = colors();
  const muted = tokens.getPropertyValue("--muted").trim();
  const grid = tokens.getPropertyValue("--grid").trim();
  const days = dataset.filter((line) => !line.hidden).flatMap((line) => line.data
    .filter((point) => valid(point.y)).map((point) => point.x));
  const xMin = days.length ? days.reduce((a, b) => Math.min(a, b)) : toDay(view.range.from);
  const xMax = Math.max(xMin + 1, days.length ? days.reduce((a, b) => Math.max(a, b)) : toDay(view.range.to));
  const width = xMax - xMin;
  const digits = dataset.some((ds) => ds.digits > 2) ? 3 : 2;
  const font = { family: tokens.getPropertyValue("--numeric").trim(), size: 12 };
  return {
    animation: false, responsive: true, maintainAspectRatio: false, parsing: false, events: [],
    color: muted,
    plugins: { legend: { display: false }, tooltip: { enabled: false } },
    scales: {
      x: {
        type: "linear", min: xMin, max: xMax,
        grid: { display: false }, border: { color: grid },
        ticks: {
          color: muted, font, maxTicksLimit: 7, precision: 0, maxRotation: 0,
          callback: (day) => width < 160 ? dateString(day).slice(5) : dateString(day).slice(2, 7),
        },
      },
      y: {
        grid: { color: grid }, border: { display: false },
        ticks: { color: muted, font, maxTicksLimit: 6, callback: (value) => format(value, digits) },
      },
    },
    font,
  };
}

function lineSummary(lines, lastDay) {
  const group = create("div", { className: "chart-meta" });
  // 표시 중인 계열의 출처가 모두 같으면 계열마다 반복하지 않고 끝에 한 번만 표시한다.
  const shown = lines.filter((line) => !line.hidden);
  const names = new Set(shown.map((line) => line.source?.name || ""));
  const shared = shown.length > 1 && names.size === 1 && shown[0].source?.name ? shown[0].source : null;
  for (const line of lines) {
    if (line.hidden) continue;
    const last = line.data.findLast((point) => valid(point.y));
    const comparison = last && last.x < lastDay ? " · 차트 마지막 날 자료 없음" : "";
    const value = last ? quantity(last.y, line.displayUnit, line.digits) : "구간 자료 없음";
    let date = last ? dateString(last.x) : line.priorDate ? "이전 관측 " + line.priorDate : "";
    if (last && line.frequency === "monthly") date = date.slice(0,7) + " 월간";
    if (line.cumulative && last) {
      const observed = line.data.filter(point => valid(point.y));
      date = dateString(observed[0].x) + " ~ " + date + " · " + observed.length + "일 관측";
    }
    const mode = line.cumulative ? " · 관측값 누계" : line.indexDate ? " · 기준 100" : "";
    group.append(create("span", {},
      line.label + mode + " ",
      create("strong", { className: "chart-latest", text: value }),
      date && " · " + date, comparison,
      !shared && line.source?.name && [" · ", sourceLink(line.source.name, line.source.url)],
    ));
  }
  if (shared) group.append(create("span", { className: "chart-source" }, "출처 ", sourceLink(shared.name, shared.url)));
  return group;
}

export function chartCard(spec, options) {
  const { dialog, onZoom, technical } = options;
  const view = { ...options.view, range: { ...options.view.range } };
  const state = preferences(spec.key, spec.lines);
  const card = create("article", { className: "card chart-card " + (spec.hero ? "hero-chart " : "") + (spec.span || "span-6") });
  const title = create("div", {}, create("h3", { text: spec.title }));
  if (spec.subtitle) title.append(create("p", { className: "meta", text: spec.subtitle }));
  const actions = create("div", { className: "action-row" });
  card.append(create("div", { className: "card-head" }, title, actions));
  const actual = spec.lines;
  if (!actual.some((line) => line.points.some((point) => valid(point.value)))) {
    card.append(empty(spec.missing || "N/A · 조회할 관측치가 없습니다."));
    return card;
  }

  const canIndex = spec.allowIndexed !== false && !actual.some((line) => line.cumulative);
  const summary = create("div", { className: "chart-meta" });
  title.append(summary);
  const chartAvailable = Boolean(globalThis.Chart);
  if (!chartAvailable) card.append(empty("그래프를 불러오지 못했습니다. 조회 구간의 값과 CSV를 제공합니다."));

  const readout = create("div", { className: "chart-readout", "aria-live": "off", "aria-atomic": "true" }, " ");
  const helpId = "chart-help-" + spec.key;
  const canvas = create("canvas", { role: "img", tabindex: 0, "aria-label": spec.title + " 시계열 차트. 좌우 방향키로 관측일 확인, 더하기와 빼기로 확대와 축소, Home으로 전체 기간, End로 최신 구간, Escape로 확대 조작 해제.", "aria-describedby": helpId });
  const wrap = create("div", { className: "chart-wrap" }, canvas);
  const legend = create("div", { className: "chart-legend", role: "group", "aria-label": "표시할 계열" });
  const controls = create("div", { className: "chart-controls" }, legend);
  const indicators = create("div");
  const rangeNote = create("p", { className: "chart-data-window meta" });
  const periodEmpty = empty("조회 기간에 표시할 관측치가 없습니다.");
  const buttonExport = create("button", { className: "button", type: "button", text: "CSV", title: "표시 중인 차트 데이터 다운로드" });
  const buttonBrush = chartAvailable && onZoom ? create("button", { className: "button", type: "button", text: "구간 선택", title: "드래그한 기간만 확대", "aria-pressed": String(state.brush) }) : null;
  const buttonZoom = chartAvailable && onZoom ? create("button", { className: "button", type: "button", text: "휠·터치 확대", "aria-pressed": String(state.zoomActive) }) : null;
  const buttonLatest = onZoom && create("button", { className: "button", type: "button", text: "최신으로", title: "현재 기간 길이를 유지하고 마지막 관측일로 이동 (End)" });
  const buttonExpand = dialog && !spec.noExpand ? create("button", { className: "button", type: "button", text: "크게 보기" }) : null;
  actions.append(...[buttonLatest, buttonZoom, buttonBrush, buttonExpand, buttonExport].filter(Boolean));
  const help = create("p", { id: helpId, className: "chart-interaction-help meta" });
  wrap.classList.toggle("drag-enabled", state.brush && Boolean(onZoom));
  let plot;
  const navigation = { view, onZoom, allDays: [], bounds: [] };
  let lastDataset = [];

  function setZoomActive(active) {
    state.zoomActive = Boolean(active && onZoom);
    buttonZoom?.setAttribute("aria-pressed", String(state.zoomActive));
    wrap.classList.toggle("zoom-enabled", state.zoomActive);
    help.textContent = state.brush ? "드래그한 구간을 확대합니다. 좌우로 이동하려면 ‘구간 선택’을 해제하세요."
      : state.zoomActive ? "드래그로 좌우 이동 · 휠이나 두 손가락으로 확대·축소 · Esc로 해제"
        : "드래그로 좌우 이동 · 차트를 클릭한 뒤 휠로 확대·축소";
  }
  setZoomActive(state.zoomActive);

  function renderPlot(updateIndicators = true) {
    if (!card.isConnected) return;
    const activeLines = actual.filter((line) => !state.hidden.has(line.id));
    const baseLine = activeLines[0];
    const overlayLines = baseLine && technical
      ? [20, 60, 120, 200].map((n, i) => [n, i + 3]).filter(([n]) => state.overlays.has("ma" + n)).map(([n, color]) => ({
        id: "ma" + n, label: "MA" + n, overlay: true, baseId: baseLine.id, color,
        points: technical.movingAverage(baseLine.points, n), unit: baseLine.unit, frequency: baseLine.frequency,
      })) : [];
    const presetIndexed = view.indexed && canIndex;
    const dataset = displayData([...actual, ...overlayLines], view.range, {
      state, indexed: presetIndexed, hero: spec.hero,
    });
    const indexDate = dataset.find((line) => !line.hidden && line.indexDate)?.indexDate;
    const days = [...new Set(dataset.filter((ds) => !ds.hidden).flatMap((ds) =>
      ds.data.flatMap((point) => valid(point.y) ? [point.x] : [])))].sort((a, b) => a - b);
    lastDataset = dataset;
    buttonExport.disabled = !days.length;
    if (buttonBrush) buttonBrush.disabled = !days.length;
    if (buttonZoom) buttonZoom.disabled = !days.length;
    wrap.hidden = !days.length || !chartAvailable;
    readout.hidden = wrap.hidden;
    help.hidden = wrap.hidden || !onZoom;
    periodEmpty.hidden = Boolean(days.length);
    const mode = indexDate ? indexDate + " = 100" : activeLines.some((line) => line.cumulative)
      ? "구간 내 관측값 누계" : view.indexed ? "원래 단위 · 기준 100 적용 불가" : "원래 단위";
    rangeNote.textContent = days.length ? mode + " · 관측 " + dateString(days[0]) + " ~ " + dateString(days.at(-1)) : "";
    rangeNote.hidden = !days.length;
    if (updateIndicators || !navigation.allDays.length) {
      const uniqueDays = new Set();
      for (const line of activeLines) for (const point of line.points) {
        if (valid(point.value) && (!view.bounds || point.date >= view.bounds.from && point.date <= view.bounds.to)) uniqueDays.add(toDay(point.date));
      }
      navigation.allDays = [...uniqueDays].sort((a, b) => a - b);
      navigation.bounds = [navigation.allDays[0], navigation.allDays.at(-1)];
    }
    if (buttonLatest) buttonLatest.disabled = !navigation.allDays.length || days.at(-1) === navigation.bounds[1];
    if (plot) {
      plot.chart.data.datasets = dataset;
      plot.days = days;
      plot.chart.options = plotOptions(view, dataset);
      plot.chart.update("none");
    } else if (days.length && chartAvailable) {
      const chart = new globalThis.Chart(canvas, {
        type: "line",
        data: { datasets: dataset },
        options: plotOptions(view, dataset),
        plugins: [crosshair],
      });
      plot = { chart, days, state, readout, view, onZoom, setZoomActive, buttonZoom };
      instances.add(plot);
      wirePlot(plot, onZoom);
    }
    if (plot) Object.assign(plot, navigation);
    const currentSummary = lineSummary(dataset, days.at(-1));
    summary.replaceChildren(...currentSummary.childNodes);
    if (updateIndicators) formatIndicators();
  }

  function formatIndicators() {
    destroyPlots(indicators);
    indicators.replaceChildren();
    if (!spec.technical || !technical) return;
    const base = actual.find((line) => !state.hidden.has(line.id));
    if (!base) return;
    const techOptions = { ...options, view, dialog: null };
    if (state.overlays.has("rsi")) {
      const points = technical.rsi(base.points, 14);
      indicators.append(chartCard({
        key: spec.key + "-rsi-" + base.id, title: base.label + " RSI(14)",
        lines: [{ id: "rsi", label: "RSI", points, color: 4, unit: "점" }],
        allowIndexed: false, noExpand: true,
      }, techOptions));
    }
    if (state.overlays.has("macd")) {
      const points = technical.macd(base.points);
      const labels = { macd: "MACD", signal: "시그널", histogram: "히스토그램" };
      indicators.append(chartCard({
        key: spec.key + "-macd-" + base.id, title: base.label + " MACD(12, 26, 9)",
        lines: Object.entries(labels).map(([id, label], index) => ({
          id, label, points: points.map((point) => ({ date: point.date, value: point[id] })),
          color: index + 2, unit: base.unit, digits: 3,
        })),
        allowIndexed: false, noExpand: true,
      }, techOptions));
    }
  }

  for (const [index, line] of actual.entries()) {
    const check = create("input", { type: spec.exclusive ? "radio" : "checkbox", name: spec.exclusive ? "fx-" + spec.key : null,
      checked: !state.hidden.has(line.id) });
    const dot = create("span", { className: "legend-dot", "aria-hidden": "true" });
    dot.style.background = "var(--series-" + (line.color || index % 8 + 1) + ")";
    check.addEventListener("change", () => {
      if (spec.exclusive) state.hidden = new Set(actual.filter((entry) => entry.id !== line.id).map((entry) => entry.id));
      else if (check.checked) state.hidden.delete(line.id);
      else state.hidden.add(line.id);
      renderPlot();
    });
    if (actual.length > 1) legend.append(create("label", {}, check, dot, line.label));
  }

  card.append(controls);
  if (spec.technical && technical) {
    const details = create("details", { className: "ta-controls", open: state.technicalOpen });
    const switches = create("div", { className: "check-group", role: "group", "aria-label": "기술적 지표" });
    for (const [key, label] of [["ma20", "MA20"], ["ma60", "MA60"], ["ma120", "MA120"], ["ma200", "MA200"], ["rsi", "RSI"], ["macd", "MACD"]]) {
      const check = create("input", { type: "checkbox", checked: state.overlays.has(key) });
      check.addEventListener("change", () => {
        if (check.checked) state.overlays.add(key);
        else state.overlays.delete(key);
        renderPlot();
      });
      switches.append(create("label", {}, check, label));
    }
    details.append(create("summary", { text: "기술적 지표" }), switches);
    details.addEventListener("toggle", () => { state.technicalOpen = details.open; });
    card.append(details);
  }
  card.append(readout, wrap, periodEmpty, rangeNote, help, indicators);
  if (spec.footnote) card.append(create("p", { className: "footnote", text: spec.footnote }));

  buttonBrush?.addEventListener("click", () => {
    state.brush = !state.brush;
    buttonBrush.setAttribute("aria-pressed", String(state.brush));
    wrap.classList.toggle("drag-enabled", state.brush);
    setZoomActive(state.zoomActive);
  });
  buttonLatest?.addEventListener("click", () => latestWindow(navigation));
  buttonZoom?.addEventListener("click", () => {
    setZoomActive(!state.zoomActive);
    if (state.zoomActive) canvas.focus({ preventScroll: true });
  });
  buttonExpand?.addEventListener("click", () => {
    const modalKey = spec.key + "-modal";
    chartPreferences.set(modalKey, { ...state, hidden: new Set(state.hidden), overlays: new Set(state.overlays) });
    const modal = chartCard({ ...spec, key: modalKey, hero: false, noExpand: true },
      { ...options, view, dialog: null });
    modal.classList.add("chart-modal");
    dialog(spec.title, modal);
  });
  buttonExport.addEventListener("click", () => {
    const columns = lastDataset.filter((ds) => !ds.hidden);
    const data = new Map();
    for (const [index, column] of columns.entries()) {
      for (const point of column.data) {
        if (!data.has(point.x)) data.set(point.x, Array(columns.length).fill(null));
        data.get(point.x)[index] = point.y;
      }
    }
    const header = ["날짜", ...columns.map((line) => line.label
      + (line.cumulative ? " 관측값 누계" : line.indexDate ? " (" + line.indexDate + "=100)" : "")
      + (line.displayUnit ? " (" + line.displayUnit + ")" : ""))];
    const rows = [...data].sort(([a], [b]) => a - b).map(([day, values]) => [dateString(day), ...values]);
    downloadCsv(spec.key + "-" + view.range.from + "_" + view.range.to + ".csv", [header, ...rows]);
  });
  rangeViews.add({ card, setRange: (range) => { view.range = { ...range }; renderPlot(false); } });
  queueMicrotask(renderPlot);
  return card;
}

export function clearSharedDate() {
  resetPointer();
  redraw();
}
