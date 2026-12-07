// The scorecard document -> view model. Pure: no DOM, no I/O. Shares are fractions, money is dollars.

const MINUS = "−";
const VARIANT_NAMES = {
  demand_limited: "Demand-limited companies",
  capacity_constrained: "Capacity-constrained companies",
};
const DATE_NAMES = { plan: "Plan date", mid: "Midyear" };
const SERIES = [
  ["target", "Plan"],
  ["run_rate", "Run rate"],
  ["weighted_pipeline", "Weighted pipeline"],
];
const STEPS = [0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5];
const DOMAIN_ROOM = 1.08; // the widest mark stays off the edge of the axis
const MAX_TICKS_PER_SIDE = 3;

// ---- formatting ------------------------------------------------------------------------------

const tenths = (share) => (Math.abs(share) * 100).toFixed(1);

export function fmtPct(share) {
  return `${tenths(share)}%`;
}

export function fmtSignedPct(share) {
  const t = tenths(share);
  if (Number(t) === 0) return "0.0%";
  return `${share > 0 ? "+" : MINUS}${t}%`;
}

export function fmtDollars(dollars, signed = false) {
  const abs = Math.abs(dollars);
  let text;
  if (abs >= 1e6) text = `$${(abs / 1e6).toFixed(2)}M`;
  else if (abs >= 1e3) text = `$${Math.round(abs / 1e3)}K`;
  else text = `$${Math.round(abs)}`;
  if (text === "$0") return text;
  if (signed) return `${dollars > 0 ? "+" : MINUS}${text}`;
  return `${dollars < 0 ? MINUS : ""}${text}`;
}

export function leanText(lean) {
  const t = fmtPct(lean);
  if (Number(tenths(lean)) === 0) return t;
  return `${t} ${lean > 0 ? "high" : "low"}`;
}

/** Seeds as a sentence fragment: runs of two or more read "a to b". */
export function joinSeeds(seeds) {
  const sorted = [...new Set(seeds)].sort((a, b) => a - b);
  const parts = [];
  for (let i = 0; i < sorted.length; ) {
    let j = i;
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j += 1;
    parts.push(j > i ? `${sorted[i]} to ${sorted[j]}` : `${sorted[i]}`);
    i = j + 1;
  }
  return parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

// ---- the shared error axis -------------------------------------------------------------------

/** A symmetric domain just wide enough for `maxAbs`, with a few round ticks. */
export function niceDomain(maxAbs) {
  const wanted = maxAbs * DOMAIN_ROOM;
  const step = STEPS.find((s) => Math.ceil(wanted / s - 1e-9) <= MAX_TICKS_PER_SIDE) ?? STEPS.at(-1);
  const sides = Math.max(1, Math.ceil(wanted / step - 1e-9));
  const max = Number((sides * step).toPrecision(10));
  const ticks = [];
  for (let k = -sides; k <= sides; k += 1) {
    const value = Number((k * step).toPrecision(10));
    const text = value === 0 ? "0%" : `${value > 0 ? "+" : MINUS}${Math.round(Math.abs(value) * 100)}%`;
    ticks.push({ value, text, left: ((value + max) / (2 * max)) * 100 });
  }
  return { max, ticks };
}

// ---- the page --------------------------------------------------------------------------------

function nameOf(variant) {
  if (VARIANT_NAMES[variant]) return VARIANT_NAMES[variant];
  const words = variant.split("_").join(" ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)} companies`;
}

function sentenceFor(label, cells) {
  const n = cells.reduce((sum, c) => sum + c.n, 0);
  const miss = cells.reduce((sum, c) => sum + c.n * c.point.typical_miss, 0) / n;
  const when = label === "mid" ? "At midyear" : "At the plan date";
  return `${when}, the average forecast miss is ${fmtPct(miss)} across ${n} synthetic companies.`;
}

function subline(meta, cells, firstLabel) {
  const seeds = joinSeeds(meta.seeds);
  const who = meta.held_out
    ? `Test companies held out of development, seeds ${seeds}. Tested once with this version`
    : `Development companies, seeds ${seeds}`;
  const counts = cells.filter((c) => c.label === firstLabel).map((c) => c.n);
  const each = counts.every((n) => n === counts[0]) ? `${counts[0]} of each kind` : `${counts.reduce((a, b) => a + b, 0)} in all`;
  return {
    text: `${counts.reduce((a, b) => a + b, 0)} ${meta.held_out ? "held-out" : "development"} synthetic companies`,
    title: `${who}, with ${each} and ${meta.draws} simulation draws per forecast.`,
  };
}

function cellView(c, meta, ctx) {
  const lean = c.point.lean;
  const [lo, hi] = meta.coverage_band;
  const share = c.range.inside / c.range.n;
  const bars = [
    { key: "forecast", name: "Forecast", value: c.point.typical_miss, own: true },
    ...SERIES.map(([key, name]) => ({ key, name, value: c.baselines[key].typical_miss, own: false })),
  ].map((b) => ({ ...b, text: fmtPct(b.value), width: (b.value / ctx.maxMiss) * 100, title: `${b.name}: average miss ${fmtPct(b.value)} of bookings` }));
  const at = (x) => ((x + ctx.axis.max) / (2 * ctx.axis.max)) * 100;
  const strip = [...c.companies]
    .sort((a, b) => a.error - b.error)
    .map((o) => ({
      seed: o.seed,
      error: o.error,
      left: at(o.error),
      low: at(o.range_low),
      high: at(o.range_high),
      inside: o.range_low <= 0 && 0 <= o.range_high,
      title: `Seed ${o.seed}: outcome ${fmtDollars(o.outcome)}, forecast ${fmtDollars(o.point)}, error ${fmtSignedPct(o.error)}, range ${fmtSignedPct(o.range_low)} to ${fmtSignedPct(o.range_high)}`,
    }));
  return {
    variant: c.variant,
    label: c.label,
    heading: DATE_NAMES[c.label] ?? c.label,
    n: c.n,
    lean: {
      text: leanText(lean),
      tone: Math.abs(lean) > meta.bias_limit ? "bad" : "",
      title: `How far the forecast runs high or low: average forecast error divided by average actual bookings. Goal: within ${fmtPct(meta.bias_limit)} of zero.`,
    },
    miss: { text: fmtPct(c.point.typical_miss) },
    range: {
      text: `${c.range.inside} of ${c.range.n} inside`,
      width: `Average width: ${fmtPct(c.range.mean_width)} of bookings`,
      tone: share < lo || share > hi ? "bad" : "",
      meter: { low: lo * 100, high: hi * 100, at: share * 100, off: share < lo || share > hi },
      title: `How often the outcome landed inside the forecast's range. The aim is ${Math.round(lo * 100)}% to ${Math.round(hi * 100)}% of companies.`,
    },
    bars,
    strip,
    // the lean's aim around zero and the cell's average, on the strip's axis
    aim: { low: at(-meta.bias_limit), high: at(meta.bias_limit), mean: at(lean), off: Math.abs(lean) > meta.bias_limit },
  };
}

function segmentTable(rows, columns, cells) {
  const find = (variant, label) => cells.find((c) => c.variant === variant && c.label === label);
  const groups = rows
    .map((r) => {
      const names = [...new Set(columns.flatMap((col) => Object.keys(find(r.variant, col.label)?.segments ?? {})))].sort();
      return {
        name: r.name,
        rows: names.map((name) => ({
          name,
          cells: columns.map((col) => {
            const s = find(r.variant, col.label)?.segments?.[name];
            return s ? { dollars: fmtDollars(s.lean_dollars, true), share: fmtSignedPct(s.lean) } : { dollars: "not available", share: "" };
          }),
        })),
      };
    })
    .filter((g) => g.rows.length);
  return groups.length ? { columns: columns.map((c) => c.name), groups } : null;
}

const pctWhole = (share) => `${Math.round(share * 100)}%`;

/** The three measures, defined once for the column headings. */
function measuresFor(meta) {
  const [lo, hi] = meta.coverage_band;
  return [
    { label: "High / low", title: `How far the forecast runs high or low: average forecast error divided by average actual bookings. Goal: within ${fmtPct(meta.bias_limit)} of zero.` },
    { label: "Average miss", title: "Typical size of the miss, high or low: average absolute forecast error as a share of each company’s actual annual bookings." },
    { label: "Range", title: `How often the outcome landed inside the forecast's range. The aim is ${pctWhole(lo)} to ${pctWhole(hi)} of companies.` },
  ];
}

export function buildScorecard(doc) {
  const { meta, cells } = doc;
  const variants = (meta.variants ?? []).filter((v) => cells.some((c) => c.variant === v));
  const labels = (meta.dates ?? ["plan", "mid"]).filter((l) => cells.some((c) => c.label === l));
  const columns = labels.map((label) => ({ label, name: DATE_NAMES[label] ?? label }));
  const headlineLabel = labels.includes("mid") ? "mid" : labels[0];
  const maxMiss = Math.max(...cells.flatMap((c) => [c.point.typical_miss, ...SERIES.map(([k]) => c.baselines[k].typical_miss)]));
  const reach = Math.max(...cells.flatMap((c) => c.companies.flatMap((o) => [o.error, o.range_low, o.range_high].map(Math.abs))));
  const ctx = { maxMiss, axis: niceDomain(reach) };
  const rows = variants.map((variant) => ({
    variant,
    name: nameOf(variant),
    cells: labels.map((label) => {
      const c = cells.find((x) => x.variant === variant && x.label === label);
      return c ? cellView(c, meta, ctx) : null;
    }),
  }));
  return {
    headline: sentenceFor(
      headlineLabel,
      cells.filter((c) => c.label === headlineLabel),
    ),
    subline: subline(meta, cells, labels[0]),
    columns: columns.map((c) => c.name),
    rows,
    axis: ctx.axis,
    measures: measuresFor(meta),
    misses: [
      { mark: "dot", text: `miss: average past ${fmtPct(meta.bias_limit)}` },
      { mark: "dot", text: `miss: inside under ${pctWhole(meta.coverage_band[0])} or over ${pctWhole(meta.coverage_band[1])}` },
      { mark: "range", text: "miss: range excludes outcome" },
    ],
    segments: segmentTable(rows, columns, cells),
    limits: meta.limits?.length ? meta.limits : null,
  };
}
