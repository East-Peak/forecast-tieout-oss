// The Pipeline created card: opportunities created per week, stacked by source group, segment or source, against their
// four-week average, with four figures over the last four complete weeks. Pure: no DOM, no I/O. Money is integer cents.
import { fmtThousands, fmtMillions, fmtSignedThousands, fmtSignedMillions, fmtDate } from "./model.js";
import { toneOf } from "./vintage-model.js";
import { registryIndex, dealLane } from "./registry-model.js";
import { valueLabel, laneKept, FILTER_DIMS } from "./filter-model.js";
import { subjectOf } from "./overview-filter-model.js";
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
/** A change in deals: "+1 deal", "−12 deals". */
export const dealCount = (n) => `${signedCount(n)} ${Math.abs(n) === 1 ? "deal" : "deals"}`;
const signedPct = (n) => (n === 0 ? "0%" : `${n < 0 ? MINUS : "+"}${Math.abs(n)}%`); // a change that rounds to nothing takes no sign

const DIMENSIONS = {
  sourcegroup: (lane) => valueLabel("source_group", lane.source_group),
  segment: (lane) => lane.segment,
  source: (lane) => valueLabel("source", lane.source),
};
const compactDate = (iso) => iso.replaceAll("-", "");

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const calendarDays = (ym) => new Date(Date.UTC(Number(ym.slice(0, 4)), Number(ym.slice(5, 7)), 0)).getUTCDate();
const monthKey = (iso) => iso.slice(0, 7).replace("-", "");

/** What a grain's columns are called and counted by: the week (Monday to Sunday) or the calendar month. */
export const GRAINS = {
  week: {
    n: 4, shown: 13, action: "buildweek", noun: "week", average: "Four-week average", last: "Last 4 complete weeks", against: "Against prior 4 weeks", short: "No prior 4 weeks",
    key: (p) => compactDate(p.start), label: (p) => fmtDate(p.start), head: (p) => `Week of ${fmtDate(p.start)}`,
  },
  month: {
    n: 3, shown: 12, action: "buildmonth", noun: "month", average: "Three-month average", last: "Last 3 complete months", against: "Against prior 3 months", short: "Not enough history",
    key: (p) => monthKey(p.start), label: (p) => `${MONTH_NAMES[Number(p.start.slice(5, 7)) - 1].slice(0, 3)} ${p.start.slice(0, 4)}`, head: (p) => `${MONTH_NAMES[Number(p.start.slice(5, 7)) - 1]} ${p.start.slice(0, 4)}`,
  },
};

/** The documents's deals as items: each read through the registry, whose lane at creation gives the segment, source group and source. A deal with no lane there (or none in the registry at all) is kept, as No lane recorded. */
function itemMaker(doc) {
  return (id, cents) => {
    const lane = dealLane(doc, id);
    const pick = (dim) => (lane ? DIMENSIONS[dim](lane) : NO_LANE);
    return { id, cents: cents ?? null, lane, sourcegroup: pick("sourcegroup"), segment: pick("segment"), source: pick("source"), group: pick("sourcegroup") };
  };
}

/**
 * Every week (or month) of the document with the deals created in it. A week's own figures are the document's; a month's
 * deals are grouped by the month of their registry creation date, and its figures are those deals' (history.monthly agrees).
 */
export function createdPeriods(doc, grain = "week", basis = "created") {
  if (basis === "evaluation") return evaluationPeriods(doc, grain);
  const make = itemMaker(doc);
  const items = (w) => w.deals.admissions.map((a) => make(a.id, a.cents));
  if (grain === "week") {
    return doc.history.weeks.map((w) => ({
      start: w.start, end: w.end, days: w.days, complete: w.days === 7, count: w.admissions, cents: w.admissions_cents, unpriced: w.admissions_without_amount, items: items(w),
    }));
  }
  const { byId, columns } = registryIndex(doc);
  const created = columns.indexOf("created");
  const months = doc.history.monthly.map((m) => ({ start: m.start, end: m.end, days: m.days, complete: m.days === calendarDays(m.month), month: m.month, items: [] }));
  const of = (ym) => months.find((m) => m.month === ym);
  for (const w of doc.history.weeks) {
    for (const item of items(w)) {
      const ym = byId.get(slug(item.id))?.[created]?.slice(0, 7);
      (of(ym) ?? of(w.start.slice(0, 7)) ?? of(w.end.slice(0, 7)))?.items.push(item);
    }
  }
  return months.map(({ month, ...m }) => ({ ...m, count: m.items.length, cents: sum(m.items.map((i) => i.cents ?? 0)), unpriced: m.items.filter((i) => i.cents === null).length }));
}

export const createdWeeks = (doc) => createdPeriods(doc, "week");

/**
 * The same periods, each with the deals that first reached Evaluation in it. A deal's recorded history (its registry images)
 * dates the first image in Evaluation, and that image's amount is the deal's amount then. A deal that never got there is in no period.
 */
function evaluationPeriods(doc, grain) {
  const make = itemMaker(doc);
  const { byId, columns } = registryIndex(doc);
  const images = columns.indexOf("images");
  const [AT, STAGE, AMOUNT] = [0, 2, 3]; // the columns of an image
  const spans = (grain === "week" ? doc.history.weeks : doc.history.monthly).map((p) => ({
    start: p.start, end: p.end, days: p.days, complete: grain === "week" ? p.days === 7 : p.days === calendarDays(p.start.slice(0, 7)), items: [],
  }));
  for (const row of byId.values()) {
    const image = (row[images] ?? []).find((i) => i[STAGE] === "Evaluation");
    const day = image?.[AT].slice(0, 10);
    spans.find((s) => day >= s.start && day <= s.end)?.items.push(make(row[0], image[AMOUNT]));
  }
  return spans.map((s) => ({ ...s, count: s.items.length, cents: sum(s.items.map((i) => i.cents ?? 0)), unpriced: s.items.filter((i) => i.cents === null).length }));
}

/**
 * The periods with only the deals the page filter keeps: a deal stays when its lane at creation matches, in every filtered
 * dimension, one of that dimension's values (values are OR, dimensions AND). Each period's figures are recomputed from what stays.
 * A deal with no lane matches no value, so it is in the unfiltered view only.
 */
export function filterPeriods(periods, filters = {}) {
  if (!FILTER_DIMS.some((d) => filters[d]?.length)) return periods;
  return periods.map((p) => {
    const items = p.items.filter((i) => laneKept(i.lane, filters));
    return { ...p, items, count: items.length, cents: sum(items.map((i) => i.cents ?? 0)), unpriced: items.filter((i) => i.cents === null).length };
  });
}

/** The periods a chart shows: the latest complete ones, the partial one after them, and the partial one before them where the history is short enough to reach it. */
export function shownPeriods(all, grain) {
  const done = all.filter((p) => p.complete);
  const kept = done.slice(-GRAINS[grain].shown);
  const edge = (p, on) => (p && !p.complete && on ? [p] : []);
  const trailing = [...edge(all[0], all.length > 1 && kept.length === done.length), ...edge(all.at(-1), true)]; // the partial periods shown, either end
  return { done, trailing, shown: [...trailing.filter((p) => p === all[0]), ...kept, ...trailing.filter((p) => p !== all[0])] };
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

/** The Pipeline created card: columns, legend, average marks, figures and words. `week` (compact start date) or `month` (YYYYMM) is the selected column. */
export function pipelineBuild(doc, { measure = "dollars", stack = "sourcegroup", basis = "created", grain = "week", week = null, month = null, filters = {} } = {}) {
  const g = GRAINS[grain];
  const reached = basis === "evaluation";
  const all = filterPeriods(createdPeriods(doc, grain, basis), filters);
  const { done, shown } = shownPeriods(all, grain);
  const pick = grain === "month" ? month : week;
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
    const span = at >= g.n - 1 ? done.slice(at - g.n + 1, at + 1) : [];
    // the span must be consecutive: a partial period between them is no period at all
    const run = span.length === g.n && span.every((x, n) => n === 0 || x.start === all[all.indexOf(span[n - 1]) + 1]?.start);
    return w.complete && run ? sum(span.map(of)) / g.n : null;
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
    const head = [g.head(w), money(w.cents), plural(w.count, "deal", "deals"), noAmount].filter(Boolean).join(" · ");
    const lines = [
      head,
      w.complete ? "" : `Partial ${g.noun}, ${w.days} days, left out of averages`,
      ...parts.filter((p) => p.value > 0).map((p) => `${p.label} ${p.text}`),
      marks[n] === null ? "" : `${g.average} ${text(Math.round(marks[n]))}`,
    ].filter(Boolean);
    return {
      id: `build:${g.key(w)}`,
      key: g.key(w),
      action: g.action,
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
      label: g.label(w),
      sub: measure === "count" ? money(w.cents) : plural(w.count, "deal", "deals"),
      top: at(of(w)),
      parts,
      avg: marks[n] === null ? null : { value: marks[n], bottom: at(marks[n]) },
      selected: g.key(w) === pick,
      tip: lines.join("\n"),
      aria: `${head}${w.complete ? "" : `, partial ${g.noun}, ${w.days} days`}`,
    };
  });

  return {
    title: reached ? "Pipeline reaching Evaluation" : "Pipeline created",
    sub: [reached ? `Amount at Evaluation, by ${g.noun} reached Evaluation` : `Amount at creation, by ${g.noun} created`, subjectOf(filters)].filter(Boolean).join(" · "),
    basis,
    measure,
    stack,
    grain,
    noun: g.noun,
    legend,
    average: g.average,
    columns,
    rowLabel: measure === "count" ? "Dollars" : "Deals",
    selected: columns.find((c) => c.selected) ?? null,
    tiles: tilesFor(done, stack, measure, home, g),
    noPlan: reached ? "No plan models Evaluation." : "No weekly or dollar creation plan exists.",
    method: [
      reached ? "Deals counted in the period they first reached Evaluation, by their recorded stage history." : `${doc.history.series.admissions}.`,
      `Amounts are those on record ${reached ? "when each deal first reached Evaluation" : "at creation"}. Partial ${g.noun}s are shown muted and left out of averages.`,
    ],
    aria: `Deals created per ${g.noun}, ${shown.length} ${g.noun}s`,
  };
}

/** The four figures over the last complete periods (four weeks, three months), against the same number before. A figure's value is plain; its `delta` (the percent, or the mover's name) carries the gain or shortfall tone. */
function tilesFor(done, stack, measure, home, g) {
  const [last, prior] = [done.slice(-g.n), done.slice(-2 * g.n, -g.n)];
  const [cents, count] = [(ws) => sum(ws.map((w) => w.cents)), (ws) => sum(ws.map((w) => w.count))];
  const compared = prior.length === g.n && last.length === g.n;
  const dealsOf = (ws) => ws.flatMap((w) => w.items);

  const deals = measure === "count";
  const first = {
    id: "last4",
    label: last.length === g.n ? g.last : last.length === 1 ? `Last complete ${g.noun}` : `Last ${last.length} complete ${g.noun}s`,
    value: deals ? plural(count(last), "deal", "deals") : money(cents(last)),
    note: deals ? money(cents(last)) : plural(count(last), "deal", "deals"),
    cents: cents(last),
    tone: "neutral",
  };

  const none = (id, label) => ({ id, label, value: "–", note: g.short, tone: "neutral" });
  const dc = cents(last) - cents(prior);
  const dn = count(last) - count(prior);
  const share = (change, base) => (base ? `${signedPct(Math.round((change / base) * 100))}` : "");
  const against = !compared
    ? none("against", g.against)
    : {
        id: "against",
        label: g.against,
        value: deals ? dealCount(dn) : signedMoney(dc),
        delta: share(deals ? dn : dc, deals ? count(prior) : cents(prior)),
        note: deals ? signedMoney(dc) : dealCount(dn),
        cents: dc,
        tone: toneOf(deals ? dn : dc),
      };

  const mover = !compared ? none("mover", "Largest mover") : moverTile(last, prior, stack, deals, home);
  const largest = dealsOf(last).reduce((best, d) => ((d.cents ?? 0) > (best?.cents ?? 0) ? d : best), null); // the deal the figure's share is of; the first of equals
  const biggest = largest?.cents ?? 0;
  const total = cents(last);
  const concentration = {
    id: "concentration",
    label: "Concentration",
    value: total ? `${Math.round((biggest / total) * 100)}%` : "–",
    note: total ? `Largest deal ${money(biggest)} of ${money(total)}` : "No dollars at creation",
    cents: biggest,
    total,
    tone: "neutral",
    ...(largest && biggest > 0 ? { act: { action: "deal", id: largest.id } } : {}), // opens the deal the share is of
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
  const show = (m) => (deals ? dealCount(m.cents) : signedMoney(m.cents));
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
