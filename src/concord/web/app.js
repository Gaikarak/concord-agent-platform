"use strict";
const $ = (s) => document.querySelector(s);
const COLOR = {mnemosyne: "#7A4FB3", regdoc: "#2747C8", covenant: "#0F7C73", quarantine: "#A8620A", thrift: "#B23A6B", tollgate: "#A4261C", lazarus: "#14213A", pgmcp: "#4B6B2A", blackbox: "#5B6780"};
const REPO = {mnemosyne: "mnemosyne-agent-memory", regdoc: "regdoc-rag", covenant: "covenant-typed-swarm", quarantine: "quarantine-code-sandbox", thrift: "thrift-llm-gateway", tollgate: "tollgate-approval-gate", lazarus: "lazarus-durable-agents", pgmcp: "pgmcp-raw", blackbox: "blackbox-trajectory-gate"};
const EXAMPLES = ["Our batch records are kept for 6 months after expiry. Are we compliant?", "We keep audit trails for 24 months. Are we compliant?", "Are our audit trails compliant?", "How long must batch production records be retained?", "What is the capital of France?"];

function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
async function api(path, opts) {
  const r = await fetch(path, opts && opts.body ? {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(opts.body)} : undefined);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
function chip(component) { const c = el("span", "chip", REPO[component] || component); c.style.setProperty("--c", COLOR[component] || "#2747C8"); return c; }

document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((x) => { x.classList.toggle("on", x === b); if (x === b) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current"); });
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== b.dataset.tab));
  if (b.dataset.tab === "parts") loadParts(); if (b.dataset.tab === "gate") loadGate();
}));

EXAMPLES.forEach((t) => { const b = el("button", null, t); b.type = "button"; b.addEventListener("click", () => { $("#q").value = t; $("#q").focus(); }); $("#chips").append(b); });

function renderRun(r) {
  const out = $("#out"); out.replaceChildren();
  const waiting = r.waiting_on && r.waiting_on.length;
  const noncompliant = r.result && !r.result.compliant;
  const v = el("div", "verdict " + (waiting ? "wait" : noncompliant ? "bad" : r.result ? "ok" : ""));
  const tag = {finding_filed: "Finding filed after approval", recorded: "Compliant, assessment recorded", finding_rejected: "Finding rejected by approver", answered: "Answered from the regulations", needs_input: "Needs one more detail", inconclusive: "Inconclusive"}[r.status];
  v.append(el("div", "tag", waiting ? "Waiting for approval before anything is filed" : tag || r.status));
  v.append(el("p", null, r.report || r.final || ""));
  if (r.evidence_sections && r.evidence_sections.length) v.append(el("div", "sources", "Evidence: § " + r.evidence_sections.join(", § ")));
  if (waiting) {
    const jump = el("button", "jump", "Go to the approval request"); jump.type = "button";
    jump.addEventListener("click", () => { const b = $("#inbox .act button"); if (b) { b.scrollIntoView({block: "center"}); b.focus(); } });
    v.append(jump);
  }
  out.append(v);
  out.append(el("h2", null, "What happened, step by step"));
  const ol = el("ol", "ledger");
  r.events.forEach((e) => {
    const li = el("li"); li.style.setProperty("--c", COLOR[e.component] || "#2747C8");
    const head = el("div"); head.append(el("span", "stage", e.stage[0].toUpperCase() + e.stage.slice(1)), chip(e.component), el("span", "ms", e.ms + " ms"));
    li.append(head, el("div", "detail", e.detail)); ol.append(li);
  });
  out.append(ol);
  if (r.swarm && r.swarm.trail) {
    const d = el("details"); d.append(el("summary", null, "Handoff hashes and generated check"));
    const pre = el("pre"); pre.textContent = "handoff chain: " + r.swarm.trail.join(" → ") + "\n\n" + r.swarm.code; d.append(pre); out.append(d);
  }
}

// The result renders below the form (and below the fold on a phone): bring it into view.
function showOut() { $("#out").scrollIntoView({behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth", block: "start"}); }

$("#ask").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const text = $("#q").value.trim() || $("#q").placeholder;
  $("#go").disabled = true; $("#busy").hidden = false;
  try { renderRun(await api("/api/runs", {body: {text}})); showOut(); await refresh(); }
  catch (e) { $("#out").replaceChildren(el("div", "verdict bad", e.message)); showOut(); }
  finally { $("#go").disabled = false; $("#busy").hidden = true; }
});
$("#q").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); $("#ask").requestSubmit(); } });

$("#teach").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const f = $("#fact").value.trim(); const st = $("#teach-status");
  if (f.length < 5) { st.className = "hint err"; st.textContent = "Write the fact as a full sentence, at least 5 characters."; return; }
  try { await api("/api/memory", {body: {fact: f}}); $("#fact").value = ""; st.className = "hint"; st.textContent = "Remembered. Later runs can use it."; }
  catch (e) { st.className = "hint err"; st.textContent = "Could not save that: " + e.message; }
});

async function refresh() {
  const [ap, fi, au, st] = await Promise.all([api("/api/approvals"), api("/api/findings"), api("/api/audit"), api("/api/stats")]);
  const inbox = $("#inbox"); inbox.replaceChildren();
  if (!ap.length) inbox.append(el("p", "hint", "Nothing is waiting. Run a non-compliant case to create an approval request."));
  ap.forEach((a) => {
    const d = el("div", "ap"); d.append(el("b", null, a.summary), el("div", "hint", "Request " + a.approval_id + ", expires " + new Date(a.expires * 1000).toLocaleDateString()));
    const act = el("div", "act"), y = el("button", null, "Approve and file"), n = el("button", "no", "Reject");
    const go = async (approve) => {
      y.disabled = n.disabled = true; d.querySelectorAll(".err").forEach((x) => x.remove());
      try { renderRun(await api(`/api/approvals/${a.approval_id}/decide`, {body: {user: "demo-reviewer", approve}})); showOut(); await refresh(); }
      catch (e) { y.disabled = n.disabled = false; const m = el("p", "hint err", "Could not record the decision: " + e.message); m.setAttribute("role", "alert"); d.append(m); }
    };
    y.addEventListener("click", () => go(true)); n.addEventListener("click", () => go(false)); act.append(y, n); d.append(act); inbox.append(d);
  });
  const fbox = $("#findings"); fbox.replaceChildren();
  if (!fi.length) fbox.append(el("p", "hint", "No rows yet."));
  else { const t = el("table"), h = el("tr"); ["Rule", "Has", "Needs", "Status"].forEach((x) => h.append(el("th", null, x))); t.append(h);
    fi.slice(0, 8).forEach((f) => { const r = el("tr"); r.append(el("td", null, f.rule.replace(/_/g, " ")), el("td", null, f.actual_months + " mo"), el("td", null, f.required_months + " mo")); const s = el("td"); s.append(el("span", "pill " + f.status, f.status)); r.append(s); t.append(r); }); fbox.append(t); }
  const abox = $("#audit"); abox.replaceChildren();
  const c = el("div", "chain " + (au.chain_valid ? "good" : "badc"), au.chain_valid ? "Chain verified: no entry has been altered" : "Chain broken at entry " + au.first_bad_seq); abox.append(c);
  const ul = el("ul", "hashes"); au.entries.slice(0, 5).forEach((e) => { const li = el("li"); li.append(el("span", null, e.event.replace(/_/g, " ") + " · " + e.actor + "  "), (() => { const k = el("code", null, e.hash.slice(0, 12)); return k; })()); ul.append(li); }); abox.append(ul);
  $("#meta").classList.remove("err");
  $("#meta").textContent = `${st.runs} runs · sandbox: ${st.sandbox_backend} · gateway cost $${st.gateway.cost_usd.toFixed(5)}, ${st.gateway.cache_hits} cache hits`;
}

async function loadParts() {
  const box = $("#partlist"); if (box.childElementCount) return;
  let parts; try { parts = await api("/api/components"); } catch (e) { box.append(el("p", "hint err", "Could not load the components: " + e.message)); return; }
  parts.forEach((p) => {
    const k = Object.keys(REPO).find((x) => REPO[x] === p.repo); const d = el("div", "part"); d.style.setProperty("--c", COLOR[k]);
    d.append(el("h3", null, p.role), el("div", "role", p.repo + " @ " + p.commit), el("p", null, p.does));
    const a = el("a", null, "View repository"); a.href = "https://github.com/Gaikarak/" + p.repo; a.target = "_blank"; a.rel = "noopener"; d.append(a); box.append(d);
  });
}

async function loadGate() {
  const box = $("#gatebox"); if (box.childElementCount) return;
  let d; try { d = await api("/api/eval"); } catch (e) { box.append(el("p", null, e.message)); return; }
  box.append(el("h1", null, "The gate grades the path, not just the answer"));
  box.append(el("p", "lede", `${d.matched} of ${d.tasks} recorded runs of this workflow still follow the same path: same tools, same order, same side effects.`));
  const g = el("div", "gate-grid"), a = el("div", "card"), b = el("div", "card");
  a.append(el("h2", null, "Safety rules it enforces")); d.rules.forEach((r) => a.append(el("div", "rule", r)));
  b.append(el("h2", null, "What a one-line change does")); b.append(el("p", "hint", d.regression_demo.change));
  d.regression_demo.results.forEach((r) => { const x = el("div", "rule"); x.append(el("b", r.blocked ? "fail" : "pass", r.id + ": " + (r.blocked ? "blocked" : "unaffected"))); r.hard.slice(0, 1).forEach((h) => x.append(el("div", "hint", h))); b.append(x); });
  g.append(a, b); box.append(g);
}

function offline(e) { const m = $("#meta"); m.classList.add("err"); m.textContent = "Cannot reach the server (" + e.message + "). Reload to retry."; }
refresh().catch(offline);
