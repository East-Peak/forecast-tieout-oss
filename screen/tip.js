// Hover values. The browser's own `title` tooltip waits about a second and needs a still pointer, so figures on
// bars and chart marks were close to unreachable. This shows the same text at once: on hover, on keyboard focus and on a tap.

const TIPPED = "[title], [data-tip]";
const STOP = "a[href], button, input, select, textarea, summary, [tabindex]";
const DENSE = 3; // more tips than this in one group are one tab stop, walked with the arrow keys

/** The tab index of each tip, given the group each is in. */
export function stopsFor(groups) {
  const size = new Map();
  for (const g of groups) size.set(g, (size.get(g) ?? 0) + 1);
  const seen = new Set();
  return groups.map((g) => {
    const first = !seen.has(g);
    seen.add(g);
    return first || size.get(g) <= DENSE ? 0 : -1;
  });
}

/** Where a key moves to in a group of `n`; null for a key that is not ours. */
export function walk(key, at, n) {
  if (key === "ArrowDown" || key === "ArrowRight") return Math.min(at + 1, n - 1);
  if (key === "ArrowUp" || key === "ArrowLeft") return Math.max(at - 1, 0);
  return key === "Home" ? 0 : key === "End" ? n - 1 : null;
}

/** Give every tip that is not inside a control a keyboard stop. A table's or a list's cells are one group; elsewhere the parent is. */
function installReach(doc) {
  const members = new WeakMap(); // a stop to the group it is walked in
  const reach = () => {
    const loose = [];
    const groups = [];
    for (const el of doc.querySelectorAll(TIPPED)) {
      if (el.closest(STOP) || el.closest("svg")) continue;
      loose.push(el);
      groups.push(el.closest(".dtable, .cmem") ?? el.parentElement);
      el.tabIndex = -1; // a tip inside this one is not a second stop
    }
    const stops = stopsFor(groups);
    const lists = new Map();
    loose.forEach((el, i) => {
      el.tabIndex = stops[i];
      if (!el.textContent.trim() && !el.hasAttribute("role")) el.setAttribute("role", "img");
      if (!lists.has(groups[i])) lists.set(groups[i], []);
      lists.get(groups[i]).push(el);
      members.set(el, lists.get(groups[i]));
    });
  };
  new MutationObserver(reach).observe(doc.body, { childList: true, subtree: true });
  reach();
  doc.addEventListener("keydown", (e) => {
    const list = members.get(e.target);
    if (!list || list.length <= DENSE) return;
    const to = walk(e.key, list.indexOf(e.target), list.length);
    if (to === null) return;
    e.preventDefault();
    e.target.tabIndex = -1;
    list[to].tabIndex = 0;
    list[to].focus();
  });
}

const GAP = 6;
const EDGE = 8;
const POINTER = 10;

/** Where the tip goes: under the anchor, flipped above if it would leave the bottom, kept inside the side edges. */
export function placeTip(anchor, size, view) {
  const below = anchor.bottom + GAP;
  const top = below + size.height > view.height - EDGE ? anchor.top - size.height - GAP : below;
  const left = Math.max(EDGE, Math.min(anchor.left, view.width - size.width - EDGE));
  return { left, top: Math.max(EDGE, top) };
}

/** Take the text off `title` (so the browser's tooltip never doubles ours) and keep it as the element's tip. */
function adopt(el) {
  const text = el.getAttribute("title");
  if (text === null) return;
  el.removeAttribute("title");
  el.dataset.tip = text;
  if (!el.textContent.trim() && !el.hasAttribute("aria-label")) el.setAttribute("aria-label", text);
}

/** The grid key (the "i" beside the legend) is a <details>: it opens on a click and, left alone, stays over the table. Close it when the pointer leaves it, on Escape, and on a click anywhere else. */
export function installInfoClose(doc = document) {
  const open = () => [...doc.querySelectorAll("details.info[open]")];
  doc.addEventListener("mouseout", (e) => {
    for (const info of open()) if (info.contains(e.target) && !info.contains(e.relatedTarget)) info.open = false;
  });
  doc.addEventListener("click", (e) => {
    const own = e.target?.closest?.("details.info");
    for (const info of open()) if (info !== own) info.open = false;
  });
  doc.addEventListener("keydown", (e) => {
    if (e.key === "Escape") for (const info of open()) info.open = false;
  });
}

export function installTips(doc = document) {
  installInfoClose(doc);
  if (typeof MutationObserver !== "undefined") installReach(doc);
  const tip = doc.createElement("div");
  tip.className = "tip";
  tip.id = "tip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  doc.body.append(tip);
  let anchor = null;

  const hide = () => {
    if (anchor?.getAttribute("aria-describedby") === tip.id) anchor.removeAttribute("aria-describedby");
    anchor = null;
    tip.hidden = true;
  };
  const move = (rect) => {
    const view = { width: doc.documentElement.clientWidth, height: doc.documentElement.clientHeight };
    const at = placeTip(rect, tip.getBoundingClientRect(), view);
    tip.style.left = `${at.left}px`;
    tip.style.top = `${at.top}px`;
  };
  // with a mouse the tip rides just under the pointer; from the keyboard it sits under the focused element
  const atPointer = (e) => ({ left: e.clientX + POINTER, right: e.clientX + POINTER, top: e.clientY - POINTER, bottom: e.clientY + POINTER });
  const show = (el, rect, text = null) => {
    adopt(el);
    if (!text && !el.dataset.tip) return hide();
    if (el !== anchor) {
      anchor = el;
      tip.textContent = text ?? el.dataset.tip;
      tip.hidden = false;
    }
    move(rect ?? el.getBoundingClientRect());
  };
  const find = (target) => (target instanceof Element ? target.closest("[title], [data-tip]") : null);

  doc.addEventListener("mouseover", (e) => {
    const el = find(e.target);
    if (el) show(el, atPointer(e));
    else hide();
  });
  doc.addEventListener("mousemove", (e) => {
    if (!anchor || tip.hidden) return;
    // the pointer is still on the anchor it was shown for, or the tip is gone (a mouseover that never came must not leave it up)
    if (anchor.isConnected && anchor.contains(e.target)) move(atPointer(e));
    else hide();
  });
  // leaving the page through an edge, or to another window, enters no element on the way out
  doc.addEventListener("mouseout", (e) => !e.relatedTarget && hide());
  doc.defaultView?.addEventListener("blur", hide);
  doc.addEventListener("focusin", (e) => {
    if (!e.target.matches?.(":focus-visible")) return;
    const el = find(e.target) ?? e.target;
    // a control with no tip of its own says what the marks inside it do
    const inner = find(e.target) ? null : [...new Set([...e.target.querySelectorAll(TIPPED)].map((x) => x.getAttribute("title") ?? x.dataset.tip))].join("\n");
    if (inner === "") return;
    show(el, null, inner);
    if (anchor === el && !el.hasAttribute("aria-describedby")) el.setAttribute("aria-describedby", tip.id);
  });
  // a finger has no hover: a tap shows the tip, unless the tap did something else and the page was drawn again
  let touch = false;
  doc.addEventListener("pointerdown", (e) => (touch = e.pointerType === "touch"), true);
  doc.addEventListener("click", (e) => {
    const el = touch ? find(e.target) : null;
    if (el) setTimeout(() => el.isConnected && show(el));
  }, true);
  doc.addEventListener("focusout", hide);
  doc.addEventListener("mousedown", hide);
  doc.addEventListener("scroll", hide, true);
  doc.addEventListener("keydown", (e) => e.key === "Escape" && hide());
  doc.documentElement.addEventListener("mouseleave", hide);
}
