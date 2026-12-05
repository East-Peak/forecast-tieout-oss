// The tie-out pages behind the sidebar: deals, plan assumptions with the gap bridge, checks. Same view models as ever.
import { buildView, segmentDetail, cellDrawer, checksView } from "./model.js";
import { ui, esc, show, pctStyle, renderTable } from "./drawer.js";
import { checkFamilies, notCompared } from "./checks-model.js";

function renderItem(v, it, d, extra = "") {
  const live = it.live;
  const rg = it.range;
  const bar =
    rg.kind === "na"
      ? ""
      : `<span class="ibar"><i class="zero"></i><i class="rg ${rg.tone}" style="${pctStyle(rg.left, rg.width)}"></i></span>`;
  const ring = it.soft ? `<i class="soft" role="img" aria-label="Sensitive estimate" title="This input’s dollar impact is sensitive to company-history weighting."></i>` : "";
  const rangeText =
    live && rg.kind !== "na"
      ? `<span class="rangetext good">${ring}${esc(v.scenario.addBack.text)} to the forecast</span>`
      : `<span class="rangetext ${rg.tone === "neutral" ? "" : rg.tone}">${ring}${rg.kind === "na" ? show(rg) : esc(rg.text)}</span>`;
  const count = it.count ? `<span class="imeta">${esc(it.count)}</span>` : "";
  const evNote = it.evidence.note ? ` title="${esc(it.evidence.note)}"` : "";
  const unlike = it.notLikeForLike ? `<span class="pill" title="${esc(it.notLikeForLike.reason)}">${esc(it.notLikeForLike.text)}</span>` : "";
  const body = `<span class="iname"><span><span class="${it.hasDrawer ? "opens" : ""}" style="font-weight:${live ? 600 : 500}">${esc(it.name)}</span>${unlike}</span><span class="imeta">${esc(it.lane)}</span></span>
    <span class="r plan">${esc(it.plan.text)}</span>
    <span class="r"><b style="font-weight:600"${evNote}>${it.evidence.kind === "na" ? show(it.evidence) : esc(it.evidence.text)}</b>${count}</span>
    <span class="ibarcell">${bar}</span>
    ${rangeText}`;
  const cls = `item cols${live ? " live" : ""}${extra}`;
  const label = it.hasEvidence ? "Evidence behind" : "Scenario for";
  return it.hasDrawer
    ? `<button type="button" class="${cls}" data-action="item" data-key="item:${esc(it.itemId)}" data-item-id="${esc(it.itemId)}" aria-label="${label} ${esc(it.name)}, ${esc(it.lane)}">${body}</button>`
    : `<div class="${cls}">${body}</div>`;
}

function renderExpansion(doc, v, r) {
  const d = segmentDetail(doc, r.name, { active: ui.active });
  const parts = d.parts
    .map(
      (p) => `<div class="part"><i class="sw" style="background:${p.color}"></i>
        <span><span class="t">${esc(p.title)}</span><br><span class="n">${esc(p.note)}</span></span>
        <span class="v ${p.tone === "neutral" ? "" : p.tone}"${p.reason ? ` title="${esc(p.reason)}"` : ""}>${esc(p.text)}${p.substituted ? "*" : ""}</span></div>`,
    )
    .join("");
  const reconcile = d.reconciles ? "" : `Unreconciled: ${esc(d.difference)} cents`;
  const items = d.items.map((it) => renderItem(v, it, d)).join("");
  const smaller = d.smaller.count
    ? `<button type="button" class="smaller" data-action="small" aria-expanded="${ui.small}"><span>${esc(d.smaller.text)}</span><span>${show(d.smaller.range)}</span></button>
       ${ui.small ? `<div class="smalllist">${d.smaller.items.map((it) => renderItem(v, it, d)).join("")}</div>` : ""}`
    : "";
  return `<div class="expand">
    <div>
      <div class="xhead"><h3>${esc(d.heading)}</h3><span class="small">${reconcile}</span></div>
      ${parts}
      <div class="part sum"><span></span><span>Gap to plan</span><span class="v">${esc(d.total.text)}</span></div>
    </div>
    <div class="items">
      <div class="cols thead"><h3>Assumptions</h3><span class="r">Plan</span><span class="r">Evidence</span>
        <span class="rng"><span>Reduces gap</span><span>Increases gap</span></span><span class="r">Annual impact</span></div>
      ${items}${smaller}
    </div>
  </div>`;
}

export function dealsHtml(doc) {
  const tab = ui.page.tab;
  const button = (id, label) => `<button type="button" data-action="deals" data-value="${id}" data-key="deals:${id}" aria-pressed="${tab === id}">${label}</button>`;
  const table = cellDrawer(doc, "Total", tab === "closed" ? "closed" : "forecast", { segmentColumn: true }).table;
  return `<main class="page"><h1>Deals</h1>
    <div class="path"><div class="period" role="group" aria-label="Deals">${button("closed", "Closed won")}${button("open", "Open")}</div></div>
    <div class="panel">${renderTable(table, "page")}</div></main>`;
}

export function assumptionsHtml(doc) {
  const v = buildView(doc, { active: ui.active });
  const names = v.rows.filter((r) => !r.isTotal).map((r) => r.name);
  const name = names.includes(ui.segment) ? ui.segment : names[0];
  const row = v.rows.find((r) => r.name === name);
  const tab = (n) => `<button type="button" data-action="segment" data-value="${esc(n)}" data-key="segment:${esc(n)}" aria-pressed="${n === name}">${esc(n)}</button>`;
  const u = v.unused;
  const unused = `<button type="button" class="link" data-action="unused" data-key="unused" aria-expanded="${ui.unused}">${esc(u.text)}</button>
    ${
      ui.unused
        ? `<ul class="plainlist">${u.notes.map((n) => `<li>${esc(n)}</li>`).join("")}${u.items
            .map((i) => `<li>${esc(i.metric)}${i.lane ? `, ${esc(i.lane)}` : ""} (${esc(i.when)}): ${esc(i.reason)}</li>`)
            .join("")}</ul>`
        : ""
    }`;
  const firm = v.firmnessLine ? `<p class="small">${esc(v.firmnessLine)}</p>` : "";
  return `<main class="page"><h1>Plan assumptions</h1>
    <div class="path"><div class="period" role="group" aria-label="Segment">${names.map(tab).join("")}</div></div>
    <div class="panel">${renderExpansion(doc, v, row)}</div><div class="foot">${unused}${firm}</div></main>`;
}

const CHECK_WORD = { ok: "Passed", failed: "Failed", skipped: "Skipped" };

/** The checks that compared nothing, in their own quiet group, each with why. */
const notComparedHtml = (list) =>
  list.length
    ? `<div class="cfams quiet"><details class="cfam quiet"><summary class="csum"><span class="cl">Not compared (${list.length})</span><span class="cn"></span><span class="cs"></span></summary><ul class="cmem">${list.map((n) => `<li class="nc"><span>${esc(n.label)}</span><span class="cd">${esc(n.reason)}</span></li>`).join("")}</ul></details></div>`
    : "";

/** The checks, grouped into families: one row each with how many passed; failed and skipped ones lead, open. */
export function checksHtml(doc) {
  const c = checksView(doc);
  const detail = (m) =>
    m.status === "failed" ? `differs by ${esc(m.difference)} ${esc(m.unit)}` : m.status === "skipped" ? `skipped${m.reason ? `, ${esc(m.reason)}` : ""}` : "";
  const member = (m) =>
    `<li class="${m.status === "ok" ? "" : m.status}"${m.basis ? ` title="${esc(m.basis)}"` : ""}><span>${esc(m.label)}${m.kind === "independent" ? ` <i class="indep" title="Compares two separately calculated sources">independent</i>` : ""}</span><span class="cd">${detail(m)}</span></li>`;
  const family = (f) => {
    const row = `<span class="cl">${esc(f.label)}</span><span class="cn">${f.passed} of ${f.total}</span><span class="cs ${f.status}">${CHECK_WORD[f.status]}</span>`;
    if (f.total === 1 && f.members[0].label === "All") return `<div class="cfam single ${f.status}"><div class="csum">${row}</div></div>`;
    return `<details class="cfam ${f.status}"${f.open ? " open" : ""}><summary class="csum">${row}</summary><ul class="cmem">${f.members.map(member).join("")}</ul></details>`;
  };
  return `<main class="page"><h1>${esc(c.text)}.</h1>
    <p class="small" style="margin-top:8px">${c.independent} of them compare independently calculated sources.</p>
    <div class="cfams">${checkFamilies(c.items).map(family).join("")}</div>${notComparedHtml(notCompared(c.items))}</main>`;
}
