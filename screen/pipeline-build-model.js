// The Pipeline created card: opportunities created per week, stacked by source group, segment or source, against their
// four-week average, with four figures over the last four complete weeks. Pure: no DOM, no I/O. Money is integer cents.
import { fmtThousands, fmtMillions, fmtSignedThousands, fmtSignedMillions, fmtDate } from "./model.js";
import { toneOf } from "./vintage-model.js";
import { registryIndex } from "./registry-model.js";
import { valueLabel } from "./filter-model.js";
import { slug } from "./deals-model.js";

export const NO_LANE = "No lane recorded";
export const NO_SOURCE = "No source recorded";
export const SHOWN_WEEKS = 13;
const HEADROOM = 0.86; // the tallest column leaves this share of the box; the rest is for its total
const PALETTE = ["var(--peak)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--highlighter)"]; // dark, light, mid, mid, light: apart by hue and by lightness
const OTHER = "var(--ink-3)";
const NEUTRAL = { [NO_SOURCE]: "var(--line-strong)", [NO_LANE]: "var(--line)" };
const MINUS = "−";

const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const pct = (n) => Number(n.toFixed(2));
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** Dollars at the size a column can print: thousands under $100K, millions above. */
export const money = (cents) => (Math.abs(cents) < 1e7 ? fmtThousands(cents) : fmtMillions(cents));
export const signedMoney = (cents) => (Math.abs(cents) < 1e7 ? fmtSignedThousands(cents) : fmtSignedMillions(cents));
const signedCount = (n) => (n === 0 ? "0" : `${n < 0 ? MINUS : "+"}${Math.abs(n)}`);
const signedPct = (n) => (n === 0 ? "0%" : `${n < 0 ? MINUS : "+"}${Math.abs(n)}%`); // a change that rounds to nothing takes no sign

const DIMENSIONS = {
  sourcegroup: (lane) => valueLabel("source_group", lane.source_group),
  segment: (lane) => lane.segment,
  source: (lane) => valueLabel("source", lane.source),
};
const compactDate = (iso) => iso.replaceAll("-", "");

/**
 * Every week of the document with the deals created in it, each read through the registry: its lane at creation gives the
 * segment, source group and source. A deal with no lane there (or none in the registry at all) is kept, as No lane recorded.
 */
export function createdWeeks(doc) {
  const { byId, lanes, columns } = registryIndex(doc);
  const at = { lane: columns.indexOf("lane_at_creation") };
  return doc.history.weeks.map((w) => ({
    start: w.start,
    end: w.end,
    days: w.days,
    complete: w.days === 7,
    count: w.admissions,
    cents: w.admissions_cents,
    unpriced: w.admissions_without_amount,
    items: w.deals.admissions.map((a) => {
      const row = byId.get(slug(a.id));
      const lane = row && row[at.lane] !== null && row[at.lane] !== undefined ? lanes[row[at.lane]] : null;
      const pick = (dim) => (lane ? DIMENSIONS[dim](lane) : NO_LANE);
      return { id: a.id, cents: a.cents ?? null, lane, sourcegroup: pick("sourcegroup"), segment: pick("segment"), source: pick("source"), group: pick("sourcegroup") };
    }),
  }));
}

/** The stack's values, largest first across `weeks`; the ones nobody recorded last. With more than the palette holds, the smallest become Other. */
function legendFor(weeks, stack, measure) {
  const totals = new Map();
  for (const w of weeks) for (const i of w.items) totals.set(i[stack], (totals.get(i[stack]) ?? 0) + (measure === "count" ? 1 : (i.cents ?? 0)));
  const real = [...totals].filter(([k]) => !NEUTRAL[k]).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([k]) => k);
  const named = real.slice(0, PALETTE.length);
  const legend = named.map((label, n) => ({ label, color: PALETTE[n], neutral: false }));
  const rest = real.slice(PALETTE.length);
  if (rest.length) legend.push({ label: "Other", color: OTHER, neutral: true, members: rest });
  for (const label of [NO_SOURCE, NO_LANE]) if (totals.has(label)) legend.push({ label, color: NEUTRAL[label], neutral: true });
  const home = new Map();
  for (const l of legend) for (const m of l.members ?? [l.label]) home.set(m, l);
  return { legend, home };
}

/** The weeks the card shows: the latest complete ones, the partial week after them, and the partial week before them where the history is short enough to reach it. */
export function shownWeeks(all) {
  const done = all.filter((w) => w.complete);
  const kept = done.slice(-SHOWN_WEEKS);
  const edge = (w, on) => (w && !w.complete && on ? [w] : []);
  return [...edge(all[0], all.length > 1 && kept.length === done.length), ...kept, ...edge(all.at(-1), true)];
}

/** The Pipeline created card: columns, legend, average marks, figures and words. `week` is the compact start date of the selected column. */
export function pipelineBuild(doc, { measure = "dollars", stack = "sourcegroup", week = null } = {}) {
  const all = createdWeeks(doc);
  const done = all.filter((w) => w.complete);
  const shown = shownWeeks(all);
  const of = (w) => (measure === "count" ? w.count : w.cents);
  const { legend, home } = legendFor(shown, stack, measure);

  const partsOf = (w) => {
    const by = new Map(legend.map((l) => [l.label, 0]));
    for (const i of w.items) {
      const label = home.get(i[stack]).label;
      by.set(label, by.get(label) + (measure === "count" ? 1 : (i.cents ?? 0)));
    }
    return by;
  };
  const average = (w) => {
    const at = done.indexOf(w);
    const four = at >= 3 ? done.slice(at - 3, at + 1) : [];
    // the four must be consecutive weeks: a partial week between them is no week at all
    const run = four.length === 4 && four.every((x, n) => n === 0 || x.start === all[all.indexOf(four[n - 1]) + 1]?.start);
    return w.complete && run ? sum(four.map(of)) / 4 : null;
  };
  const marks = shown.map(average);
  const top = Math.max(1, ...shown.map(of), ...marks.map((m) => m ?? 0));
  const at = (v) => pct((v / (top / HEADROOM)) * 100);
  const text = (v) => (measure === "count" ? String(v) : money(v));

  const columns = shown.map((w, n) => {
    let level = 0;
    const by = partsOf(w);
    const parts = legend.map((l) => {
      const value = by.get(l.label);
      const part = { label: l.label, color: l.color, value, text: text(value), bottom: at(level), height: at(value) };
      level += value;
      return part;
    });
    const noAmount = w.unpriced ? `${plural(w.unpriced, "deal", "deals")} without an amount` : "";
    const head = [`Week of ${fmtDate(w.start)}`, money(w.cents), plural(w.count, "deal", "deals"), noAmount].filter(Boolean).join(" · ");
    const lines = [
      head,
      w.complete ? "" : `Partial week, ${w.days} days, left out of averages`,
      ...parts.filter((p) => p.value > 0).map((p) => `${p.label} ${p.text}`),
      marks[n] === null ? "" : `Four-week average ${text(Math.round(marks[n]))}`,
    ].filter(Boolean);
    return {
      id: `build:${compactDate(w.start)}`,
      week: compactDate(w.start),
      start: w.start,
      end: w.end,
      days: w.days,
      partial: !w.complete,
      count: w.count,
      cents: w.cents,
      unpriced: w.unpriced,
      total: of(w),
      text: text(of(w)),
      label: fmtDate(w.start),
      sub: measure === "count" ? money(w.cents) : plural(w.count, "deal", "deals"),
      top: at(of(w)),
      parts,
      avg: marks[n] === null ? null : { value: marks[n], bottom: at(marks[n]) },
      selected: compactDate(w.start) === week,
      tip: lines.join("\n"),
      aria: `${head}${w.complete ? "" : `, partial week, ${w.days} days`}`,
    };
  });

  return {
    title: "Pipeline created",
    sub: "Amount at creation, by week created",
    measure,
    stack,
    legend,
    average: "Four-week average",
    columns,
    rowLabel: measure === "count" ? "Dollars" : "Deals",
    selected: columns.find((c) => c.selected) ?? null,
    tiles: tilesFor(done, stack, measure, home),
    noPlan: "No weekly or dollar creation plan exists.",
    method: [`${doc.history.series.admissions}.`, "Amounts are those on record at creation. Partial weeks are shown muted and left out of averages."],
    aria: `Deals created per week, ${shown.length} weeks`,
  };
}

/** The four figures over the last four complete weeks, against the four before. A figure's value is plain; its `delta` (the percent, or the mover's name) carries the gain or shortfall tone. */
function tilesFor(done, stack, measure, home) {
  const [last, prior] = [done.slice(-4), done.slice(-8, -4)];
  const [cents, count] = [(ws) => sum(ws.map((w) => w.cents)), (ws) => sum(ws.map((w) => w.count))];
  const compared = prior.length === 4 && last.length === 4;
  const dealsOf = (ws) => ws.flatMap((w) => w.items);

  const deals = measure === "count";
  const first = {
    id: "last4",
    label: last.length === 1 ? "Last complete week" : `Last ${last.length} complete weeks`,
    value: deals ? plural(count(last), "deal", "deals") : money(cents(last)),
    note: deals ? money(cents(last)) : plural(count(last), "deal", "deals"),
    cents: cents(last),
    tone: "neutral",
  };

  const none = (id, label) => ({ id, label, value: "–", note: "No prior 4 weeks", tone: "neutral" });
  const dc = cents(last) - cents(prior);
  const dn = count(last) - count(prior);
  const share = (change, base) => (base ? `${signedPct(Math.round((change / base) * 100))}` : "");
  const against = !compared
    ? none("against", "Against prior 4 weeks")
    : {
        id: "against",
        label: "Against prior 4 weeks",
        value: deals ? `${signedCount(dn)} deals` : signedMoney(dc),
        delta: share(deals ? dn : dc, deals ? count(prior) : cents(prior)),
        note: deals ? signedMoney(dc) : `${signedCount(dn)} deals`,
        cents: dc,
        tone: toneOf(deals ? dn : dc),
      };

  const mover = !compared ? none("mover", "Largest mover") : moverTile(last, prior, stack, deals, home);
  const biggest = Math.max(0, ...dealsOf(last).map((d) => d.cents ?? 0));
  const total = cents(last);
  const concentration = {
    id: "concentration",
    label: "Concentration",
    value: total ? `${Math.round((biggest / total) * 100)}%` : "–",
    note: total ? `Largest deal ${money(biggest)} of ${money(total)}` : "No dollars at creation",
    cents: biggest,
    total,
    tone: "neutral",
  };
  return [first, against, mover, concentration];
}

/** The stack value whose total moved most between the two windows, and the next two. */
function moverTile(last, prior, stack, deals, home) {
  const sums = (ws) => {
    const m = new Map();
    for (const w of ws) for (const i of w.items) {
      const label = home.get(i[stack])?.label ?? i[stack];
      m.set(label, (m.get(label) ?? 0) + (deals ? 1 : (i.cents ?? 0)));
    }
    return m;
  };
  const [a, p] = [sums(last), sums(prior)];
  const moves = [...new Set([...a.keys(), ...p.keys()])]
    .map((name) => ({ name, cents: (a.get(name) ?? 0) - (p.get(name) ?? 0) }))
    .sort((x, y) => Math.abs(y.cents) - Math.abs(x.cents) || x.name.localeCompare(y.name));
  const show = (m) => (deals ? `${signedCount(m.cents)} deals` : signedMoney(m.cents));
  const [top, ...rest] = moves;
  return {
    id: "mover",
    label: "Largest mover",
    value: top ? show(top) : "–",
    name: top?.name ?? "",
    delta: top?.name ?? "",
    cents: top?.cents ?? 0,
    tone: top ? toneOf(top.cents) : "neutral",
    next: rest.slice(0, 2),
    note: rest.length ? rest.slice(0, 2).map((m) => `${m.name} ${show(m)}`).join(" · ") : "",
  };
}
