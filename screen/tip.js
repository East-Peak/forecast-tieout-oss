// Hover values. The browser's own `title` tooltip waits about a second and needs a still pointer, so figures on
// bars and chart marks were close to unreachable. This shows the same text at once, on hover and on keyboard focus.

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

export function installTips(doc = document) {
  const tip = doc.createElement("div");
  tip.className = "tip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  doc.body.append(tip);
  let anchor = null;

  const hide = () => {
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
  const show = (el, rect) => {
    adopt(el);
    if (!el.dataset.tip) return hide();
    if (el !== anchor) {
      anchor = el;
      tip.textContent = el.dataset.tip;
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
    if (anchor && !tip.hidden) anchor.isConnected ? move(atPointer(e)) : hide();
  });
  doc.addEventListener("focusin", (e) => {
    const el = find(e.target);
    if (el && e.target.matches(":focus-visible")) show(el);
  });
  doc.addEventListener("focusout", hide);
  doc.addEventListener("mousedown", hide);
  doc.addEventListener("scroll", hide, true);
  doc.addEventListener("keydown", (e) => e.key === "Escape" && hide());
  doc.documentElement.addEventListener("mouseleave", hide);
}
