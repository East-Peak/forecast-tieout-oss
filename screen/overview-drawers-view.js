// The Month, Open-pipeline-week and Forecast drawers, laid out. Every figure, label and tip comes from overview-drawers-model.js.
import { esc, head, figureBox, methodBlock } from "./drawer.js";

const pct = (n) => `${Number(n.toFixed(2))}%`;
const tone = (t) => (t === "behind" || t === "ahead" ? t : "");

/** The drawer's three (or two) figures, in the cell drawers' own figure boxes. A tone adds a dot after the value, never a color on it. */
export const figuresHtml = (boxes) =>
  `<div class="rates${boxes.length < 3 ? " two" : ""}">${boxes.map((b) => figureBox({ tone: tone(b.tone), label: esc(b.label), value: esc(b.text), note: esc(b.note) })).join("")}</div>`;

/** One titled block of a drawer: its title, a short right-hand caption, then the marks. */
export const sectionHtml = (title, right, inner, caption = "") =>
  `<section class="od-sec"><div class="od-h"><h3>${esc(title)}</h3>${right ? `<span class="od-r">${right}</span>` : ""}</div>${inner}${caption ? `<div class="od-cap">${esc(caption)}</div>` : ""}</section>`;

/** A legend entry: a swatch (solid, hatched or a dot) and its word. */
export const keyHtml = (items) => `<span class="od-key">${items.map(([word, cls]) => `<span><i class="od-sw ${cls}"></i>${esc(word)}</span>`).join("")}</span>`;

/** A bar of one value against a scale, with the plan's tick where there is one. `cls` colors and hatches it. */
export const trackHtml = (pctWidth, planPct, cls) =>
  `<span class="od-track"><i class="od-fill ${cls}" style="width:${pct(pctWidth)}"></i>${planPct === null ? "" : `<i class="od-tick" style="left:${pct(planPct)}"></i>`}</span>`;

/** A deal table: a header row and one row per deal, each opening the deal drawer as every deal row does. `cells` give each cell's markup. */
export function dealGrid(columns, widths, rows, cells) {
  const tpl = `style="grid-template-columns:${widths}"`;
  const th = columns.map((c) => `<div${c.align ? ' class="r"' : ""}>${esc(c.label)}</div>`).join("");
  const body = rows
    .map((r) => `<div class="deal" data-deal-row="${esc(r.id)}" ${tpl}>${columns
      .map((c) => {
        if (c.key === "id") return `<div class="id"><button type="button" class="idlink" data-action="deal" data-deal-id="${esc(r.id)}" data-key="deal:${esc(r.id)}">${esc(r.id)}</button></div>`;
        return cells[c.key] ? cells[c.key](r) : `<div${c.align ? ' class="r"' : ""}>${esc(r[c.key])}</div>`;
      })
      .join("")}</div>`)
    .join("");
  return `<div class="dtable fit od-table"><div class="deal h" ${tpl}>${th}</div>${body}</div>`;
}

const winCell = (r) => `<div class="od-win"><span class="od-wbar"><i style="width:${pct(r.win * 100)}"></i></span><span>${r.win > 0 && r.win < 0.005 ? "<1%" : `${Math.round(r.win * 100)}%`}</span></div>`;
const bold = (key, align = "r") => (r) => `<div class="${align} amt">${esc(r[key])}</div>`;

// ---- the month drawer --------------------------------------------------------------------------------

function monthChart(m) {
  const shut = m.chart.filter((c) => c.closed).length;
  const cols = m.chart
    .map((c) => {
      const h = pct(c.pct * 0.45);
      const side = c.tone === "behind" ? "dn" : "up";
      const label = c.cents === null ? "" : `<span class="od-mv ${side}" style="${side === "up" ? "bottom" : "top"}:calc(50% + ${h} + 2px)">${esc(c.text)}</span>`;
      return `<button type="button" class="od-mcol${c.selected ? " here" : ""}" data-action="ov" data-ov="${esc(c.id)}" data-key="odm:${esc(c.id)}" data-tip="${esc(c.tip)}" aria-label="${esc(c.aria)}"${c.selected ? ' aria-current="true"' : ""}>
        <span class="od-plot"><i class="od-bar ${side} ${c.tone}${c.closed ? "" : " fc"}" style="height:${h}"></i>${label}</span><span class="od-ml">${esc(c.label)}</span></button>`;
    })
    .join("");
  const divide = shut > 0 && shut < m.chart.length ? `<i class="od-asof" style="left:${pct((shut / m.chart.length) * 100)}"></i>` : "";
  return `<div class="od-mchart" role="group" aria-label="Each month against plan">${cols}<i class="od-zero"></i>${divide}</div>`;
}

function segmentRows(m) {
  const cls = m.closed ? "peak" : "fc blue";
  return `<div class="od-rows">${m.segments
    .map((s) => {
      const inner = `<span class="od-name">${esc(s.name)}</span>${trackHtml(s.pct, s.planPct, cls)}<b class="od-val">${esc(s.text)}</b><span class="od-diff ${tone(s.tone)}">${esc(s.diffText)}</span>`;
      const label = `${s.name}, ${m.name}: ${s.text}, ${s.diffText}`;
      return s.link
        ? `<button type="button" class="od-row" data-action="segmonth" data-row="${esc(s.link.row)}" data-period="${esc(s.link.period)}" data-key="odseg:${esc(s.name)}" aria-label="${esc(label)}">${inner}</button>`
        : `<div class="od-row" role="group" aria-label="${esc(label)}">${inner}</div>`;
    })
    .join("")}</div>`;
}

function monthDeals(m) {
  const d = m.deals;
  if (!d) return "";
  const widths = d.kind === "open" ? "112px minmax(0,.9fr) minmax(0,1fr) minmax(0,.9fr) 72px 104px 88px" : "112px minmax(0,.9fr) minmax(0,1fr) 92px 88px";
  const cells = d.kind === "open" ? { win: winCell, expected: bold("expected") } : { bookings: bold("bookings") };
  return sectionHtml(d.title, esc(d.right), dealGrid(d.columns, widths, d.rows, cells));
}

/** The month drawer. */
export function monthDrawerHtml(model) {
  const v = model.month;
  const legend = keyHtml([["booked", "peak"], ["forecast", "peak fc"], ["behind", "behind"]]);
  return `<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head(model.title, model.subtitle)}
    ${figuresHtml(model.boxes)}
    ${sectionHtml("Each month against plan", legend, monthChart(v), "$M against plan. Click a month to switch.")}
    ${sectionHtml(`${v.name} by segment`, "tick = plan", segmentRows(v))}
    ${monthDeals(v)}${methodBlock(model.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</aside>`;
}

// ---- the open-pipeline week drawer -------------------------------------------------------------------

/** A small line over every week end, as the Overview draws it: each week a band that switches the drawer to that week, the selected week's dot kept lit. */
function lineChart(c, cls) {
  const pts = c.points.map((p) => `${(p.x * 7.6).toFixed(1)},${(p.y * 0.8).toFixed(1)}`).join(" ");
  const gap = c.points.length > 1 ? c.points[1].x - c.points[0].x : 100;
  const here = c.points.find((p) => p.selected);
  const bands = c.points
    .map((p) => `<button type="button" class="ov-band ahead${p.selected ? " peak" : ""}" style="left:${pct(p.x - gap / 2)};width:${pct(gap)};--y:${pct(p.y)}" data-action="ov" data-ov="${esc(p.id)}" data-key="odw:${cls}:${esc(p.id)}" data-tip="${esc(p.tip)}" aria-label="${esc(p.aria)}"${p.selected ? ' aria-current="true"' : ""}></button>`)
    .join("");
  return `<div class="od-line ${cls}"><span class="od-cap">${esc(c.label)}</span><div class="ov-plot line" role="group" aria-label="${esc(c.label)} by week">
    <svg viewBox="0 0 760 80" preserveAspectRatio="none" aria-hidden="true"><line class="od-selrule" vector-effect="non-scaling-stroke" x1="${(here.x * 7.6).toFixed(1)}" x2="${(here.x * 7.6).toFixed(1)}" y1="0" y2="80"/><polyline class="ov-act" vector-effect="non-scaling-stroke" points="${pts}"/></svg>${bands}</div></div>`;
}

function movedRows(moved) {
  return `<div class="od-rows">${moved
    .map(
      (m) => `<button type="button" class="od-row mv" data-action="ov" data-ov="${esc(m.id)}" data-key="odmv:${esc(m.name)}" aria-label="${esc(`${m.name}: ${m.text}, ${m.countText}`)}"><span class="od-name">${esc(m.name)}</span>${trackHtml(m.pct, null, m.color)}<b class="od-val">${esc(m.text)}</b><span class="od-diff">${esc(m.countText)}</span></button>`,
    )
    .join("")}</div>`;
}

/** The open-pipeline week drawer. */
export function openWeekDrawerHtml(model) {
  const v = model.open;
  const created = v.created ? sectionHtml(v.created.title, esc(v.created.right), dealGrid(v.created.columns, "minmax(0,1.4fr) minmax(0,1fr) 100px", v.created.rows, { amount: bold("amount") })) : "";
  return `<aside class="drawer od" role="dialog" aria-modal="false" aria-labelledby="dtitle">${head(model.title, model.subtitle)}
    ${figuresHtml(model.boxes)}
    ${sectionHtml(v.title, "click any week", `${lineChart(v.charts[0], "face")}${lineChart(v.charts[1], "count")}`)}
    ${v.moved ? sectionHtml("What moved that week", "click a bar for its deals", movedRows(v.moved)) : ""}
    ${created}${methodBlock(model.method.map((n) => `<p class="ov-note">${esc(n)}</p>`).join(""))}</aside>`;
}
