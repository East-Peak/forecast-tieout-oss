// The tie-out pages behind the sidebar: deals, plan assumptions with the gap bridge, checks. Same view models as ever.
import { buildView, segmentDetail, cellDrawer, checksView } from "./model.js";
import { ui, esc, show, pctStyle, renderTable } from "./drawer.js";

function renderItem(v, it, d, extra = "") {
  const live = it.live;
  const rg = it.range;
  const bar =
    rg.kind === "na"
      ? ""
      : `<span class="ibar"><i class="zero"></i><i class="rg ${rg.tone}" style="${pctStyle(rg.left, rg.width)}"></i></span>`;
  const ring = it.soft ? `<i class="soft" role="img" aria-label="soft" title="This input's dollars move a lot with how much the model leans on the wider company."></i>` : "";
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
  const label = it.hasEvidence ? "Evidence behind" : "What if, for";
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
  const reconcile = d.reconciles
    ? "the four parts add up exactly"
    : `the four parts differ from the gap by ${esc(d.difference)} cents`;
  const items = d.items.map((it) => renderItem(v, it, d)).join("");
  const smaller = d.smaller.count
    ? `<button type="button" class="smaller" data-action="small" aria-expanded="${ui.small}"><span>${esc(d.smaller.text)}</span><span>${show(d.smaller.range)}</span></button>
       ${ui.small ? `<div class="smalllist">${d.smaller.items.map((it) => renderItem(v, it, d)).join("")}</div>` : ""}`
    : "";
  return `<div class="expand">
    <div>
      <div class="xhead"><h3>${esc(d.heading)}</h3><span class="small">${reconcile}</span></div>
      ${parts}
      <div class="part sum"><span></span><span>Gap to target</span><span class="v">${esc(d.total.text)}</span></div>
    </div>
    <div class="items">
      <div class="cols thead"><h3>Plan assumptions against evidence</h3><span class="r">Plan</span><span class="r">Running at</span>
        <span class="rng"><span>shrinks</span><span>adds</span></span><span class="r">Worth, this year</span></div>
      ${items}${smaller}
    </div>
  </div>`;
}

export function dealsHtml(doc) {
  const tab = ui.page.tab;
  const button = (id, label) => `<button type="button" data-action="deals" data-value="${id}" data-key="deals:${id}" aria-pressed="${tab === id}">${label}</button>`;
  const table = cellDrawer(doc, "Total", tab === "closed" ? "closed" : "forecast", { segmentColumn: true }).table;
  return `<main class="page"><h1>The deals behind the grid: closed to date, and the open ones the forecast counts on.</h1>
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
  return `<main class="page"><h1>Where the plan's own inputs and the evidence part ways, and what the gap is made of.</h1>
    <div class="path"><div class="period" role="group" aria-label="Segment">${names.map(tab).join("")}</div></div>
    <div class="panel">${renderExpansion(doc, v, row)}</div><div class="foot">${unused}${firm}</div></main>`;
}

export function checksHtml(doc) {
  const c = checksView(doc);
  const what = (i) => (i.status === "failed" ? `differs by ${esc(i.difference)} ${esc(i.unit)}` : i.status === "skipped" ? `skipped${i.reason ? `, ${esc(i.reason)}` : ""}` : "ok");
  const items = c.items
    .map((i) => `<li class="${i.status === "failed" ? "fail" : i.status === "skipped" ? "skip" : ""}"${i.basis ? ` title="${esc(i.basis)}"` : ""}>${esc(i.name)}: ${what(i)}${i.kind === "independent" ? " (independent)" : ""}</li>`)
    .join("");
  return `<main class="page"><h1>${esc(c.text)}.</h1>
    <p class="small" style="margin-top:8px">${c.independent} of them compare two separately computed sources.</p>
    <ul class="plainlist checks">${items}</ul></main>`;
}
