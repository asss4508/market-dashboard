import { create, sourceLink, table } from "./dom.mjs";
import { etfPercent } from "./etf-format.mjs";

let active = null;
let sequence = 0;

function holdingsList(fund) {
  const snapshot = fund.latest;
  if (!snapshot?.complete || !Array.isArray(snapshot.holdings) || !snapshot.holdings.length) {
    return create("p", { className: "etf-holdings-empty",
      text: fund.statusReason || "확인된 구성종목 공시가 없습니다." });
  }
  const sorted = [...snapshot.holdings].sort((a, b) => {
    const hasA = Number.isFinite(a.weightPct);
    const hasB = Number.isFinite(b.weightPct);
    return Number(hasB) - Number(hasA) || (hasA ? b.weightPct - a.weightPct : 0)
      || a.name.localeCompare(b.name, "ko");
  });
  const rows = sorted.map(row => {
    const kind = { cash: "현금", settlement: "설정현금액" }[row.assetType];
    const name = create("span", { className: "etf-holdings-security" },
      create("strong", { text: row.name }),
      create("small", { text: [kind, row.code].filter(Boolean).join(" · ") }));
    const weight = Number.isFinite(row.weightPct) ? etfPercent(row.weightPct) : "미공표";
    return [name, create("span", { className: "etf-holdings-weight", text: weight })];
  });
  return table(["구성 항목", "비중"], rows, {
    className: "etf-holdings-scroll", label: fund.name + " 전체 구성종목", numeric: [1],
  });
}

function position(trigger, panel) {
  const rect = trigger.getBoundingClientRect();
  const width = document.documentElement.clientWidth;
  const height = document.documentElement.clientHeight;
  const pad = 8;
  const bounds = panel.getBoundingClientRect();
  let left = rect.right + pad;
  let top = rect.top - 18;
  if (left + bounds.width > width - pad) {
    left = rect.left - bounds.width - pad;
    if (left < pad) {
      left = rect.left;
      top = rect.bottom + pad;
      if (top + bounds.height > height - pad) top = rect.top - bounds.height - pad;
    }
  }
  panel.style.left = Math.max(pad, Math.min(left, width - pad - bounds.width)) + "px";
  panel.style.top = Math.max(pad, Math.min(top, height - pad - bounds.height)) + "px";
}

export function holdingsTrigger(fund) {
  const trigger = create("button", { type: "button", className: "etf-holdings-trigger",
    "aria-label": fund.name + " 구성종목", "aria-haspopup": "dialog", "aria-expanded": "false", text: fund.name });
  let restoringFocus = false;

  function show() {
    if (active?.trigger === trigger) {
      active.cancelClose();
      return active;
    }
    active?.close();
    const id = "etf-holdings-" + ++sequence;
    const title = create("h4", { id: id + "-title", text: fund.name });
    const closeButton = create("button", { type: "button", className: "button", text: "닫기",
      "aria-label": "구성종목 닫기" });
    const snapshot = fund.latest;
    const meta = [fund.issuer, snapshot?.date && "보유 공시 " + snapshot.date,
      snapshot?.complete && snapshot.holdings?.length && snapshot.holdings.length + "개 구성 항목"].filter(Boolean).join(" · ");
    const panel = create("section", { id, className: "etf-holdings-popover", role: "dialog",
      "aria-labelledby": title.id },
      create("header", {}, create("div", {}, title, create("p", { text: meta })), closeButton),
      holdingsList(fund),
      fund.sourceUrl && create("footer", {}, sourceLink("운용사 공시 원문 ↗", fund.sourceUrl)));
    // Place it next to the trigger in the tab order. The native top layer also
    // keeps the popup outside the ranking table's scroll clipping.
    const nativePopover = typeof panel.showPopover === "function";
    if (nativePopover) {
      panel.setAttribute("popover", "manual");
      trigger.after(panel);
      panel.showPopover();
    } else {
      document.body.append(panel);
    }
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-controls", id);
    position(trigger, panel);
    let timer;
    const controller = new AbortController();
    const signal = controller.signal;
    const observer = new MutationObserver(() => {
      if (!trigger.isConnected || !panel.isConnected) close();
    });
    observer.observe(document.body, { childList: true, subtree: true });
    const cancelClose = () => clearTimeout(timer);
    function close(restore = false) {
      cancelClose();
      controller.abort();
      observer.disconnect();
      active = null;
      trigger.setAttribute("aria-expanded", "false");
      trigger.removeAttribute("aria-controls");
      panel.remove();
      if (restore && trigger.isConnected) {
        restoringFocus = true;
        trigger.focus({ preventScroll: true });
        restoringFocus = false;
      }
    }
    const contains = target => target instanceof Node && (target === trigger || panel.contains(target));
    const waitToClose = () => {
      cancelClose();
      timer = setTimeout(() => {
        if (!panel.matches(":hover") && !trigger.matches(":hover") && !contains(document.activeElement)) close();
      }, 230);
    };
    function reposition(event) {
      if (event.target instanceof Node && panel.contains(event.target)) return;
      const anchor = trigger.getBoundingClientRect();
      if (anchor.bottom <= 0 || anchor.right <= 0 || anchor.top >= innerHeight || anchor.left >= innerWidth) close();
      else position(trigger, panel);
    }
    closeButton.onclick = () => close(true);
    panel.addEventListener("pointerenter", cancelClose, { signal });
    panel.addEventListener("pointerleave", waitToClose, { signal });
    trigger.addEventListener("pointerleave", waitToClose, { signal });
    document.addEventListener("pointerdown", event => { if (!contains(event.target)) close(); }, { capture: true, signal });
    document.addEventListener("focusin", event => { if (!contains(event.target)) close(); }, { signal });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape") {
        event.preventDefault();
        close(panel.contains(document.activeElement));
      }
    }, { signal });
    window.addEventListener("resize", reposition, { signal });
    window.addEventListener("scroll", reposition, { capture: true, passive: true, signal });
    active = { trigger, close, cancelClose, focusList: () =>
      (panel.querySelector(".etf-holdings-scroll") || closeButton).focus({ preventScroll: true }) };
    return active;
  }
  trigger.addEventListener("pointerenter", event => { if (event.pointerType !== "touch") show(); });
  trigger.addEventListener("focus", () => { if (!restoringFocus) show(); });
  trigger.addEventListener("click", event => {
    const preview = show();
    if (event.detail === 0) preview.focusList();
  });
  trigger.addEventListener("keydown", event => {
    if (event.key === "ArrowDown") { event.preventDefault(); show().focusList(); }
  });
  return trigger;
}
