// What a deal's recorded history says: each recorded image against the one before it, the deal's events, and the amount as recorded over recorded time. Pure: no DOM, no I/O.
import { fmtDollars, fmtDate } from "./model.js";

const EVENT_LABEL = { close_won: "Closed won", close_lost: "Closed lost", reopen: "Reopened", delete: "Deleted", restore: "Restored" };
const KEY = [
  { shape: "line", text: "amount as recorded" },
  { shape: "stage", text: "stage change" },
  { shape: "other", text: "other change" },
];
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const day = (stamp) => stamp.slice(0, 10);
const money = (cents) => (typeof cents === "number" ? fmtDollars(cents) : "None");
const when = (iso) => (iso ? fmtDate(day(iso), true) : "None");
const [AT, , STAGE, AMOUNT, CLOSE] = [0, 1, 2, 3, 4]; // the columns of an image

/** The fields an image changes from the one before it, as from and to. An image that repeats it is an "Other" change. */
function changesOf(image, before) {
  const changes = [
    ...(image[STAGE] !== before[STAGE] ? [{ field: "Stage", from: before[STAGE], to: image[STAGE] }] : []),
    ...(image[AMOUNT] !== before[AMOUNT] ? [{ field: "Amount", from: money(before[AMOUNT]), to: money(image[AMOUNT]) }] : []),
    ...(image[CLOSE] !== before[CLOSE] ? [{ field: "Close date", from: when(before[CLOSE]), to: when(image[CLOSE]) }] : []),
  ];
  return changes.length ? changes : [{ field: "Other", from: null, to: null }];
}

/** The moment the deal was last closed and not since reopened, or null where it ends open (or deleted). */
function closedAt(events) {
  let at = null;
  for (const [kind, , recorded] of events) {
    if (kind === "close_won" || kind === "close_lost") at = recorded;
    else if (kind === "reopen" || kind === "restore") at = null;
  }
  return at;
}

/** The amount as a step line over recorded time: positions are fractions of the width and the amount's range. */
function chartOf(images) {
  if (images.length < 2) return null;
  const times = images.map((i) => Date.parse(i[AT]));
  const span = times.at(-1) - times[0];
  const amounts = images.map((i) => i[AMOUNT] ?? 0);
  const lo = Math.min(...amounts);
  const hi = Math.max(...amounts);
  const x = (i) => (span > 0 ? (times[i] - times[0]) / span : i / (images.length - 1));
  const y = (i) => (hi > lo ? (amounts[i] - lo) / (hi - lo) : 0.5);
  const path = [];
  const push = (p) => {
    const last = path.at(-1);
    if (!last || last.x !== p.x || last.y !== p.y) path.push(p);
  };
  images.forEach((_, i) => {
    if (i) push({ x: x(i), y: y(i - 1) });
    push({ x: x(i), y: y(i) });
  });
  const marks = images.map((image, i) => {
    const stage = i === 0 || image[STAGE] !== images[i - 1][STAGE];
    return { x: x(i), y: y(i), kind: stage ? "stage" : "other", title: `${fmtDate(day(image[AT]), true)}: ${image[STAGE]}, ${money(image[AMOUNT])}` };
  });
  const labels = images.flatMap((image, i) => (i === 0 || image[AMOUNT] !== images[i - 1][AMOUNT] ? [{ x: x(i), y: y(i), text: money(image[AMOUNT]) }] : []));
  return { path, marks, labels, start: fmtDate(day(images[0][AT]), true), end: fmtDate(day(images.at(-1)[AT]), true), key: KEY, label: `Amount as recorded, ${plural(images.length, "change")}` };
}

/** What the "Recorded history" section shows for one registry deal (an object by column name). */
export function historyView(deal) {
  const images = deal.images;
  const closed = closedAt(deal.events);
  const after = (image) => closed !== null && image[AT] > closed;
  const rows = images.map((image, i) => ({
    at: image[AT],
    date: fmtDate(day(image[AT]), true),
    created: i === 0,
    changes: i === 0 ? [] : changesOf(image, images[i - 1]),
    stage: image[STAGE],
    amountCents: image[AMOUNT],
    afterClose: after(image),
  }));
  const late = rows.filter((r) => r.afterClose).length;
  return {
    count: rows.length,
    countText: rows.length > 1 ? `${plural(rows.length - 1, "change")} since created` : "No changes since created",
    chart: chartOf(images),
    events: deal.events.map(([kind, business, recorded]) => ({ kind, label: EVENT_LABEL[kind] ?? kind, text: `${EVENT_LABEL[kind] ?? kind} ${fmtDate(business, true)}${day(recorded) === business ? "" : ` · recorded ${fmtDate(day(recorded), true)}`}` })),
    afterClose: late ? { count: late, text: `${plural(late, "change")} recorded after close` } : null,
    rows,
  };
}
