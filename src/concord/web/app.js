import { open } from "./stage.js";

const $ = (s) => document.querySelector(s);
const REPO = {mnemosyne: "mnemosyne-agent-memory", regdoc: "regdoc-rag", covenant: "covenant-typed-swarm", quarantine: "quarantine-code-sandbox", thrift: "thrift-llm-gateway", tollgate: "tollgate-approval-gate", lazarus: "lazarus-durable-agents", pgmcp: "pgmcp-raw", blackbox: "blackbox-trajectory-gate"};
let scene = null, current = null;
const SMOOTH = matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth";
const EXAMPLES = ["Our batch records are kept for 6 months after expiry. Are we compliant?", "We keep audit trails for 24 months. Are we compliant?", "Are our audit trails compliant?", "How long must batch production records be retained?", "What is the capital of France?"];

function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
async function api(path, opts) {
  const r = await fetch(path, opts && opts.body ? {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(opts.body)} : undefined);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}

document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((x) => { if (x === b) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current"); });
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== b.dataset.tab));
  scene?.show(b.dataset.tab === "gate" ? "blackbox" : null); scrollTo(0, 0);
  if (b.dataset.tab === "parts") loadParts(); if (b.dataset.tab === "gate") loadGate();
}));

EXAMPLES.forEach((t) => { const b = el("button", null, t); b.type = "button"; b.addEventListener("click", () => { $("#q").value = t; $("#ask").requestSubmit(); scrollTo({ top: 0, behavior: SMOOTH }); }); $("#examples").append(b); });

const HEADLINE = { finding_filed: "Approved and filed", recorded: "Compliant", finding_rejected: "Rejected, nothing was filed", finding_expired: "Expired, nothing was filed", answered: "Answered from the regulations", needs_input: "Needs one more detail", inconclusive: "Inconclusive" };

function decision(approval, onDone) {
  const act = el("div", "act"), y = el("button", "primary approve", "Approve and file"), n = el("button", null, "Reject"), box = el("div");
  const go = async (approve) => {
    y.disabled = n.disabled = true; box.querySelectorAll(".err").forEach((x) => x.remove());
    try { onDone(await api(`/api/approvals/${approval.approval_id}/decide`, { body: { user: "demo-reviewer", approve } })); await refresh(); }
    catch (e) { y.disabled = n.disabled = false; const m = el("p", "hint err", "Could not record the decision: " + e.message); m.setAttribute("role", "alert"); box.append(m); }
  };
  y.type = n.type = "button"; y.addEventListener("click", () => go(true)); n.addEventListener("click", () => go(false)); act.append(y, n); box.append(act); return box;
}

// Steps appear as the request reaches each component; the verdict comes last, as it did on the server.
async function renderRun(r, replay) {
  const out = $("#out"), waiting = r.waiting_on?.length, failed = r.result && !r.result.compliant;
  const v = el("section", "verdict " + (waiting ? "wait" : r.status === "finding_rejected" ? "bad" : r.status === "finding_filed" || r.status === "recorded" ? "ok" : ""));
  v.append(el("h2", null, waiting ? "This needs your decision" : HEADLINE[r.status] || r.status), el("p", null, r.report || r.final || ""));
  if (r.evidence_sections?.length) v.append(el("p", "hint", "Evidence: § " + r.evidence_sections.join(", § ")));
  if (waiting && r.approval) v.append(el("p", "ask-line", "File this finding in the database?"), decision(r.approval, (next) => { renderRun(next); scene?.decide(next); }));
  const ol = el("ol", "timeline");
  r.events.forEach((e) => {
    const li = el("li", failed && e.component === "quarantine" ? "alert" : "");
    li.append(el("span", "stage-name", e.stage[0].toUpperCase() + e.stage.slice(1)), el("span", "by", REPO[e.component] || e.component), el("span", "ms", e.ms + " ms"), el("div", "detail", e.detail)); ol.append(li);
  });
  const code = el("details", "code");
  if (r.swarm?.trail) { const pre = el("pre"); pre.textContent = "handoff chain: " + r.swarm.trail.join(" → ") + "\n\n" + r.swarm.code; code.append(el("summary", null, "Generated check and handoff hashes"), pre); }
  const rest = r.swarm?.trail ? [v, ol, code] : [v, ol];
  if (!replay || !scene) { out.replaceChildren(...rest); return; }
  const steps = [...ol.children]; steps.forEach((li) => (li.hidden = true)); out.replaceChildren(ol);
  await scene.play(r, (i) => { steps[i].hidden = false; });
  steps.forEach((li) => (li.hidden = false)); if (current === r) out.replaceChildren(...rest);
}

$("#ask").addEventListener("submit", async (ev) => {
  ev.preventDefault(); if ($("#go").disabled) return; const text = $("#q").value.trim() || $("#q").placeholder; $("#q").value = text;
  $("#go").disabled = true; $("#busy").hidden = false; $("#out").replaceChildren(); current = null; scene?.start();
  try { current = await api("/api/runs", { body: { text } }); await renderRun(current, true); await refresh(); if (innerWidth < 960) $("#out").scrollIntoView({ behavior: SMOOTH, block: "start" }); }
  catch (e) { scene?.fail(); const m = el("p", "err", e.message); m.setAttribute("role", "alert"); $("#out").replaceChildren(m); }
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
  const inbox = $("#inbox"), others = ap.filter((a) => a.approval_id !== current?.approval?.approval_id); inbox.replaceChildren(); $("#inbox-block").hidden = !others.length;
  others.forEach((a) => {
    const d = el("div", "ap"); d.append(el("b", null, a.summary), el("div", "hint", "Request " + a.approval_id + ", expires " + new Date(a.expires * 1000).toLocaleDateString()));
    d.append(decision(a, (next) => { current = next; renderRun(next); scene?.decide(next); scrollTo({ top: 0, behavior: SMOOTH }); })); inbox.append(d);
  });
  const fbox = $("#findings"); fbox.replaceChildren();
  if (!fi.length) fbox.append(el("p", "hint", "No rows yet."));
  else { const t = el("table"), h = el("tr"); ["Rule", "Has", "Needs", "Status"].forEach((x) => h.append(el("th", null, x))); t.append(h);
    fi.slice(0, 8).forEach((f) => { const r = el("tr"); r.append(el("td", null, f.rule.replace(/_/g, " ")), el("td", null, f.actual_months + " mo"), el("td", null, f.required_months + " mo")); const s = el("td"); s.append(el("span", "pill " + f.status, f.status)); r.append(s); t.append(r); }); fbox.append(t); }
  const abox = $("#audit"); abox.replaceChildren();
  const c = el("div", "chain " + (au.chain_valid ? "good" : "badc"), au.chain_valid ? "Chain verified: no entry has been altered" : "Chain broken at entry " + au.first_bad_seq); abox.append(c);
  const ul = el("ul", "hashes"); au.entries.slice(0, 5).forEach((e) => { const li = el("li"); li.append(el("span", null, e.event.replace(/_/g, " ") + " by " + e.actor), (() => { const k = el("code", null, e.hash.slice(0, 12)); return k; })()); ul.append(li); }); abox.append(ul);
  $("#meta").classList.remove("err");
  $("#meta").textContent = `${st.runs} runs so far. Sandbox: ${st.sandbox_backend}. Gateway cost $${st.gateway.cost_usd.toFixed(5)} with ${st.gateway.cache_hits} cache hits.`;
}

async function loadParts() {
  const box = $("#partlist"); if (box.childElementCount) return;
  let parts; try { parts = await api("/api/components"); } catch (e) { box.append(el("p", "hint err", "Could not load the components: " + e.message)); return; }
  parts.forEach((p) => {
    const key = Object.keys(REPO).find((x) => REPO[x] === p.repo), d = el("section", "part"), a = el("a", null, p.repo); a.href = "https://github.com/Gaikarak/" + p.repo; a.target = "_blank"; a.rel = "noopener";
    d.append(el("h2", null, p.role), el("p", null, p.does), a, el("span", "hint", " pinned at " + p.commit)); box.append(d);
    for (const [on, off] of [["mouseenter", "mouseleave"], ["focusin", "focusout"]]) { d.addEventListener(on, () => scene?.show(key)); d.addEventListener(off, () => scene?.show(null)); }
  });
}

async function loadGate() {
  const box = $("#gatebox"); if (box.childElementCount) return;
  let d; try { d = await api("/api/eval"); } catch (e) { box.append(el("p", null, e.message)); return; }
  box.append(el("h1", null, "The gate grades the path, not just the answer"));
  box.append(el("p", "lede", `${d.matched} of ${d.tasks} recorded runs of this workflow still follow the same path: same tools, same order, same side effects.`));
  const a = el("section", "block"), b = el("section", "block");
  a.append(el("h2", null, "Safety rules it enforces")); d.rules.forEach((r) => a.append(el("div", "rule", r)));
  b.append(el("h2", null, "What a one-line change does")); b.append(el("p", "hint", d.regression_demo.change));
  d.regression_demo.results.forEach((r) => { const x = el("div", "rule"); x.append(el("b", r.blocked ? "fail" : "pass", r.id + ": " + (r.blocked ? "blocked" : "unaffected"))); r.hard.slice(0, 1).forEach((h) => x.append(el("div", "hint", h))); b.append(x); });
  box.append(b, a);
}

function offline(e) { const m = $("#meta"); m.classList.add("err"); m.textContent = "Cannot reach the server (" + e.message + "). Reload to retry."; }
refresh().catch(offline);
import("./scene.js").then(({ build }) => { scene = open($("#stage"), build); }).catch((e) => { console.info("3D scene unavailable:", e.message); $("#stage").hidden = true; });
