// The checks page: the engine's checks grouped into families, one row each. Pure: no DOM, no I/O.
import { metricLabel } from "./model.js";

/** A check's family: its name without the part that varies (what follows the first ":" or "@"). */
export const checkStem = (raw) => raw.split(/[:@]/, 1)[0];

const WORDS = { mqls: "MQLs", target: "plan" };
const capital = (text) => `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
const plain = (token) => token.replace(/_/g, " ");

/** The varying part of a check's name as a short path: "Win rate · Enterprise · Marketing", "Bookings · actual". */
export function memberLabel(raw) {
  const stem = checkStem(raw);
  const rest = raw.slice(stem.length);
  if (!rest) return "All";
  if (rest.startsWith("@")) {
    const [metric, pairs = ""] = rest.slice(1).split("|");
    const values = pairs.split(";").filter(Boolean).map((pair) => pair.split("=").pop());
    return [capital(metricLabel(metric)), ...values].join(" · ");
  }
  const tokens = rest.slice(1).split(":");
  return tokens.map((t, i) => (i === 0 ? capital(WORDS[t] ?? plain(t)) : (WORDS[t] ?? plain(t)))).join(" · ");
}

/** A family's label, in the page's own words (plan, not target; source, not lane). */
export function familyLabel(stem) {
  return capital(
    plain(stem.replace(/^funnel_/, "").replace(/source_lane/g, "source").replace(/lane/g, "source").replace(/target/g, "plan")),
  );
}

const RANK = { failed: 0, skipped: 1, ok: 2 };

/** One family per stem, in document order; failed ones lead, then skipped; those two open, the rest closed. */
export function checkFamilies(items) {
  const byStem = new Map();
  for (const it of items) {
    const stem = checkStem(it.raw);
    if (!byStem.has(stem)) byStem.set(stem, []);
    byStem.get(stem).push(it);
  }
  const families = [...byStem].map(([stem, list]) => {
    const members = list
      .map((it, i) => ({ label: memberLabel(it.raw), status: it.status, kind: it.kind, reason: it.reason ?? null, basis: it.basis ?? null, difference: it.difference, unit: it.unit, i }))
      .sort((a, b) => RANK[a.status] - RANK[b.status] || a.i - b.i)
      .map(({ i, ...m }) => m);
    const status = members.some((m) => m.status === "failed") ? "failed" : members.some((m) => m.status === "skipped") ? "skipped" : "ok";
    return { stem, label: familyLabel(stem), members, total: members.length, passed: members.filter((m) => m.status === "ok").length, status, open: status !== "ok", independent: members.filter((m) => m.kind === "independent").length };
  });
  return families.map((f, i) => ({ f, i })).sort((a, b) => RANK[a.f.status] - RANK[b.f.status] || a.i - b.i).map(({ f }) => f);
}
