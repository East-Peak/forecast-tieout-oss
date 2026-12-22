// The tie-out pages behind the sidebar: deals, plan assumptions with the gap bridge, checks. Same view models as ever.
import { buildView, segmentDetail, gapSteps, cellDrawer, checksView } from "./model.js";
import { ui, esc, show, pctStyle, renderTable } from "./drawer.js";
import { checkFamilies, notCompared } from "./checks-model.js";
import { pipelineBuildHtml, filterCard } from "./pipeline-build-view.js";

/** What a row's figures and dollars rest on, where that is not plain from the figures: one short line each, always in sight. */
const spoken = (action, m, impact) => `${action}: plan ${m.plan.text}, evidence ${m.evidence.text}, impact ${impact}${m.basis.map((l) => `. ${l}`).join("")}`;
const basisHtml = (lines) => lines.map((l) => `<span class="ibasis">${esc(l)}</span>`).join("");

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
      ? `<span class="rangetext good" data-col="What-if impact">${ring}${esc(v.scenario.addBack.text)} to the forecast</span>`
      : `<span class="rangetext ${rg.tone === "neutral" ? "" : rg.tone}" data-col="What-if impact">${ring}${rg.kind === "na" ? show(rg) : esc(rg.text)}</span>`;
  const count = `<span class="imeta">${it.count ? esc(it.count) : ""}</span>`; // always there, so the count line is reserved
  const evNote = it.evidence.note ? ` title="${esc(it.evidence.note)}"` : "";
  const unlike = it.notLikeForLike ? `<span class="pill">${esc(it.notLikeForLike.text)}</span>` : "";
  const body = `<span class="iname"><span><span class="nm${it.hasDrawer ? " opens" : ""}"${it.nameTip ? ` title="${esc(it.nameTip)}"` : ""}>${esc(it.name)}</span>${unlike}</span><span class="imeta">${esc(it.lane)}</span>${basisHtml(it.basis)}</span>
    <span class="r plan" data-col="Plan">${esc(it.plan.text)}</span>
    <span class="r" data-col="Evidence"><b${evNote}>${it.evidence.kind === "na" ? show(it.evidence) : esc(it.evidence.text)}</b>${count}</span>
    <span class="ibarcell">${bar}</span>
    ${rangeText}`;
  const cls = `item cols${live ? " live" : ""}${extra}`;
  const label = it.hasEvidence ? "Evidence behind" : "Scenario for";
  return it.hasDrawer
    ? `<button type="button" class="${cls}" data-action="item" data-key="item:${esc(it.itemId)}" data-item-id="${esc(it.itemId)}"${it.ownerSegment ? ` data-segment="${esc(it.ownerSegment)}"` : ""} aria-label="${esc(spoken(`${label} ${it.name}, ${it.lane}`, it, v.scenario && live ? v.scenario.addBack.text : rg.text))}">${body}</button>`
    : `<div class="${cls}">${body}</div>`;
}

/** An overall row: the lane row's columns for the plan's own target, pressed to filter the lanes beneath to its items. */
function renderOverall(r) {
  const rg = r.range;
  const bar = rg.kind === "na" ? "" : `<span class="ibar"><i class="zero"></i><i class="rg ${rg.tone}" style="${pctStyle(rg.left, rg.width)}"></i></span>`;
  const unlike = r.notLikeForLike ? `<span class="pill">${esc(r.notLikeForLike.text)}</span>` : "";
  const tone = r.impactTone === "neutral" ? "" : ` ${r.impactTone}`;
  return `<button type="button" class="item cols${r.selected ? " sel" : ""}" data-action="overall" data-value="${esc(r.metric)}" data-key="overall:${esc(r.metric)}" aria-pressed="${r.selected}" aria-label="${esc(spoken(`${r.selected ? "Show all lanes instead of" : "Show the lanes behind"} ${r.name}`, r, rg.text))}">
    <span class="iname"><span><span class="nm"${r.nameTip ? ` title="${esc(r.nameTip)}"` : ""}>${esc(r.name)}</span>${unlike}</span><span class="imeta">${esc(r.lane)}</span>${basisHtml(r.basis)}</span>
    <span class="r plan" data-col="Plan">${esc(r.plan.text)}</span>
    <span class="r" data-col="Evidence"><b>${r.evidence.kind === "na" ? show(r.evidence) : esc(r.evidence.text)}</b><span class="imeta">${esc(r.evidenceSub)}</span></span>
    <span class="ibarcell">${bar}</span>
    <span class="rangetext${tone}" data-col="What-if impact">${rg.kind === "na" ? show(rg) : esc(rg.text)}<span class="imeta">${esc(r.impactSub)}</span></span></button>`;
}

function renderExpansion(doc, v, r, footer = "") {
  const d = segmentDetail(doc, r.name, { active: ui.active, overall: ui.overall });
  const g = gapSteps(doc, r.name, { active: ui.active });
  const pc = (n) => `${Number((n * 100).toFixed(2))}%`;
  const row = (s, cls, name, toned, jump = null) => {
    const edge = s.side === "left" ? `right:${pc(1 - s.labelAt)}` : `left:${pc(s.labelAt)}`;
    const tone = s.tone === "neutral" ? "" : ` ${s.tone}`;
    const open = jump ? `<button type="button" class="${cls} jump" data-action="jump" data-target="${jump}" data-key="jump:${jump}" aria-label="${esc([`Show the assumptions behind ${name}: ${s.text}`, s.note].filter(Boolean).join(". "))}">` : `<div class="${cls}">`;
    return `${open}<span class="sl"><span>${esc(name)}</span>${[s.note, s.id === "plan_never_tied" ? unused : ""].filter(Boolean).map((n) => `<span class="snote">${esc(n)}</span>`).join("")}</span>
      <span class="strack"><i class="szero" style="left:${pc(g.zero)}"></i><i class="sbar${toned ? tone : ""}" style="left:${pc(s.left)};width:${pc(s.width)}"></i><span class="sval${tone}" style="${edge}"${s.reason ? ` title="${esc(s.reason)}"` : ""}>${esc(s.text)}${s.substituted ? "*" : ""}</span></span>${jump ? "</button>" : "</div>"}`;
  };
  const unused = v.unused.unusedAtFreeze ? `${v.unused.unusedAtFreeze} inputs unused at freeze, company-wide` : "";
  const parts =
    g.steps.map((s) => row(s, "step", s.label, true, s.id === "assumptions_not_holding" ? "assumption-items" : null)).join("") +
    row(g.total, "step sum", "Gap to plan", false) +
    (g.scenario ? row(g.scenario, "step scen", "Gap with scenario", true) : "");
  const reconcile = d.reconciles ? "" : `Unreconciled: ${esc(d.difference)} cents`;
  const group = (label, attrs = "") => (d.laneGroup ? `<div class="group"${attrs}>${esc(label)}</div>` : "");
  const overall = d.overall.length ? group("Overall") + d.overall.map(renderOverall).join("") + group(d.laneGroup, ` id="by-lane" tabindex="-1"`) : "";
  const items = d.items.map((it) => renderItem(v, it, d)).join("");
  const smaller = d.smaller.count
    ? `<button type="button" class="smaller" data-action="small" aria-expanded="${ui.small}"><span><i class="chev" aria-hidden="true"></i>${esc(d.smaller.text)}</span><span>${d.smaller.range ? show(d.smaller.range) : ""}</span></button>
       ${ui.small ? `<div class="smalllist">${d.smaller.items.map((it) => renderItem(v, it, d)).join("")}</div>` : ""}`
    : "";
  return `<div class="expand">
    <div>
      <div class="xhead"><h3>${esc(d.heading)}</h3><span class="small">${reconcile}</span></div>
      <div class="steps">${parts}</div>
    </div>
    <div class="items" id="assumption-items" tabindex="-1">
      <div class="cols thead"><h3>Assumptions</h3><span class="r">Plan</span><span class="r">Evidence</span>
        <span class="rng"><span>Below plan</span><span>Above plan</span></span><span class="r" title="One input changed at a time. Ranges do not add up to the walk.">What-if impact</span></div>
      ${overall}${items}${smaller}
    </div>
    ${footer ? `<div class="cfoot">${footer}</div>` : ""}
  </div>`;
}

export function dealsHtml(doc) {
  const tab = ui.page.tab;
  const button = (id, label) => `<button type="button" data-action="deals" data-value="${id}" data-key="deals:${id}" aria-pressed="${tab === id}">${label}</button>`;
  const tabs = `<div class="path"><div class="period" role="group" aria-label="Deals">${button("build", "Build")}${button("open", "Open")}${button("closed", "Closed won")}</div></div>`;
  const page = (body) => `<main class="page"><h1>Pipeline</h1>\n    ${tabs}\n    <div class="pb">${filterCard(doc)}${body}</div></main>`; // the page filter sits under the tabs on all three
  if (tab === "build") return page(pipelineBuildHtml(doc));
  const table = cellDrawer(doc, "Total", tab === "closed" ? "closed" : "forecast", { segmentColumn: true, filters: ui.filters ?? {} }).table;
  return page(`<div id="deals-table" class="panel sheet" tabindex="-1">${renderTable(table, "page")}</div>`);
}

export function assumptionsHtml(doc) {
  const v = buildView(doc, { active: ui.active });
  const names = v.rows.map((r) => r.name); // Overall (the roll-up, read-only) first, then each segment, where its inputs are edited
  const name = names.includes(ui.segment) ? ui.segment : names[0];
  const row = v.rows.find((r) => r.name === name);
  const tab = (n) => `<button type="button" data-action="segment" data-value="${esc(n)}" data-key="segment:${esc(n)}" aria-pressed="${n === name}">${n === "Total" ? "Overall" : esc(n)}</button>`;
  const u = v.unused;
  const unused = `<button type="button" class="link" data-action="unused" data-key="unused" aria-expanded="${ui.unused}">${esc(u.text)}</button>
    ${
      ui.unused
        ? `${u.notes.length ? `<ul class="plainlist">${u.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}<div class="unused-card"><table class="unused"><thead><tr>${["Input", "Segment", "Lane", "Unused at", "Reason"].map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${u.items
            .map((i) => `<tr><td>${esc(i.metric)}</td><td>${esc(i.segment || "All")}</td><td>${esc(i.lane)}</td><td>${esc(i.when)}</td><td class="why">${esc(i.why)}</td></tr>`)
            .join("")}</tbody></table></div>`
        : ""
    }`;
  const firm = v.firmnessLine ? `<p class="small">${esc(v.firmnessLine)}</p>` : "";
  return `<main class="page"><h1>Plan assumptions</h1>
    <div class="path"><div class="period" role="group" aria-label="Segment">${names.map(tab).join("")}</div></div>
    <div class="panel">${renderExpansion(doc, v, row, unused + firm)}</div></main>`;
}

const CHECK_WORD = { ok: "Passed", failed: "Failed", skipped: "Skipped" };

/** The checks that compared nothing, in their own quiet group, each with why. */
const notComparedHtml = (list) =>
  list.length
    ? `<div class="cfams quiet"><details class="cfam quiet" id="not-compared" tabindex="-1"><summary class="csum"><span class="cl">Not compared (${list.length})</span><span class="cn"></span><span class="cs"></span></summary><ul class="cmem">${list.map((n) => `<li class="nc"><span title="${esc(n.raw)}">${esc(n.label)}</span><span class="cd">${esc(n.reason)}</span></li>`).join("")}</ul></details></div>`
    : "";

/** The header sentence; its not-compared count goes to the list of those checks, which opens. */
function headerHtml(c) {
  const [lead, ...rest] = c.text.split(" · ");
  const last = rest.at(-1)?.match(/^(\d+) not compared$/);
  if (!last) return esc(c.text);
  return `${esc([lead, ...rest.slice(0, -1)].join(" · "))} · <button type="button" class="inline" data-action="jump" data-target="not-compared" data-key="jump:not-compared" aria-label="Show the ${last[1]} checks that compared nothing">${esc(rest.at(-1))}</button>`;
}

/** The checks, grouped into families: one row each with how many passed; failed and skipped ones lead, open. */
export function checksHtml(doc) {
  const c = checksView(doc);
  const detail = (m) =>
    m.status === "failed" ? `differs by ${esc(m.difference)} ${esc(m.unit)}` : m.status === "skipped" ? `skipped${m.reason ? `, ${esc(m.reason)}` : ""}` : "";
  const member = (m) =>
    `<li class="${m.status === "ok" ? "" : m.status}"${m.basis ? ` title="${esc(m.basis)}"` : ""}><span title="${esc(m.raw)}">${esc(m.label)}${m.kind === "independent" ? ` <i class="indep" title="Compares two separately calculated sources">independent</i>` : ""}</span><span class="cd">${detail(m)}</span></li>`;
  const family = (f) => {
    const row = `<span class="cl">${esc(f.label)}</span><span class="cn">${f.passed} of ${f.total}</span><span class="cs ${f.status}">${CHECK_WORD[f.status]}</span>`;
    if (f.total === 1 && f.members[0].label === "All") return `<div class="cfam single ${f.status}"><div class="csum">${row}</div></div>`;
    return `<details class="cfam ${f.status}"${f.open ? " open" : ""}><summary class="csum">${row}</summary><ul class="cmem">${f.members.map(member).join("")}</ul></details>`;
  };
  return `<main class="page"><h1>${headerHtml(c)}.</h1>
    <p class="small" style="margin-top:8px">${c.independent} independent source comparisons</p>
    <div class="cfams">${checkFamilies(c.items).map(family).join("")}</div>${notComparedHtml(notCompared(c.items))}</main>`;
}
