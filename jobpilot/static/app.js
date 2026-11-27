// JobPilot dashboard (vanilla JS, talks to the local FastAPI server)
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STATUS = ["new", "saved", "applied", "oa", "interview", "offer", "rejected", "skipped"];
const STATUS_LABEL = { new: "New", saved: "Saved", applied: "Applied", oa: "Online test", interview: "Interviewing", offer: "Offer", rejected: "Rejected", skipped: "Skipped" };
let STATE = { stats: {}, profile: null, current: null };

async function api(path, opts = {}) {
  const o = { ...opts, headers: { "X-JobPilot": "1", ...(opts.headers || {}) } };
  if (o.body && !(o.body instanceof FormData)) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.body); }
  const r = await fetch(path, o);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : r.statusText);
  return data;
}
function toast(msg, ms = 3500) { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms); }
async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = "Working…";
  try { return await fn(); } catch (e) { toast("⚠ " + e.message, 6000); } finally { btn.disabled = false; btn.textContent = label; }
}

// ---------- tabs ----------
$$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
function showTab(name) {
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + name));
  ({ jobs: loadJobs, tracker: loadTracker, referrals: loadReferrals, profile: loadProfile, sources: loadSources })[name]();
  try { localStorage.setItem("jp-tab", name); } catch {}
}

// ---------- stats ----------
async function loadStats() {
  const s = (STATE.stats = await api("/api/stats"));
  const bs = s.by_status || {};
  const applied = ["applied", "oa", "interview", "offer", "rejected"].reduce((a, k) => a + (bs[k] || 0), 0);
  $("#stats").innerHTML = [
    ["To apply (eligible)", (s.by_eligibility || {}).eligible || 0],
    ["New & eligible", s.new_eligible],
    ["Due in 7 days", s.due_this_week],
    ["Applied", applied],
    ["Interviews", (bs.oa || 0) + (bs.interview || 0)],
    ["Offers", bs.offer || 0],
    ["Contacts", s.contacts],
  ].map(([l, v]) => `<div class="stat"><b>${v ?? 0}</b><span>${l}</span></div>`).join("") +
    (s.llm_available || s.demo ? "" : `<div class="stat" style="border-color:var(--warn)"><b>AI off</b><span>Add API key in Sources & settings</span></div>`);
  if (s.demo) { $("#demo-banner").hidden = false; $("#demo-repo").href = s.repo; }
  $("#refresh-state").textContent = s.running ? "Fetching…" : s.last_run ? "Last fetch " + timeAgo(s.last_run) : "";
}
function timeAgo(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 1 ? "just now" : m < 60 ? m + "m ago" : m < 1440 ? Math.round(m / 60) + "h ago" : Math.round(m / 1440) + "d ago";
}

// ---------- job pool ----------
function deadlineCell(j) {
  if (!j.deadline) return `<span class="dl est">-</span>`;
  const days = Math.ceil((new Date(j.deadline) - new Date(new Date().toDateString())) / 86400000);
  const cls = j.deadline_source === "estimated" ? "est" : days < 0 ? "est" : days <= 3 ? "urgent" : days <= 7 ? "soon" : "";
  const rel = days < 0 ? "closed?" : days === 0 ? "today" : days + "d";
  const title = { estimated: "Estimated (posted + N days); no deadline stated", extracted: "Found in JD", source: "From the job board", manual: "Set by you" }[j.deadline_source] || "";
  return `<span class="dl ${cls}" title="${title}">${j.deadline_source === "estimated" ? "~" : ""}${esc(j.deadline)} <small>(${rel})</small></span>`;
}
const pill = (s) => `<span class="pill ${s || "neutral"}">${s === "ineligible" ? "not eligible" : s || "-"}</span>`;
const scoreCls = (n) => (n >= 75 ? "hi" : n >= 55 ? "mid" : "lo");

async function loadJobs() {
  const p = new URLSearchParams({ q: $("#f-q").value, eligibility_status: $("#f-elig").value, status: $("#f-status").value, sort: $("#f-sort").value });
  const jobs = await api("/api/jobs?" + p);
  $("#jobs-empty").hidden = jobs.length > 0;
  $("#jobs-body").innerHTML = jobs.map((j) => `
    <tr data-id="${j.id}">
      <td>${deadlineCell(j)}</td>
      <td class="title-cell">${esc(j.title)}${j.is_new ? '<span class="newdot">NEW</span>' : ""}${j.salary ? `<br><small class="muted">${esc(j.salary)}</small>` : ""}</td>
      <td>${esc(j.company)}</td>
      <td><small>${esc(j.location)}${j.remote && !/remote/i.test(j.location || "") ? " · remote" : ""}</small></td>
      <td>${pill(j.eligibility_status)}</td>
      <td><span class="score ${scoreCls(j.ats_score)}">${j.ats_score ?? "-"}</span></td>
      <td><small>${esc(j.source)}</small></td>
      <td><small>${STATUS_LABEL[j.status] || j.status}</small></td>
    </tr>`).join("");
  $$("#jobs-body tr").forEach((tr) => tr.addEventListener("click", () => openJob(tr.dataset.id)));
  loadStats();
}
["#f-elig", "#f-status", "#f-sort"].forEach((s) => $(s).addEventListener("change", loadJobs));
$("#f-q").addEventListener("input", debounce(loadJobs, 300));
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

$("#btn-add").onclick = () => ($("#add-box").hidden = !$("#add-box").hidden);
$("#add-cancel").onclick = () => ($("#add-box").hidden = true);
$("#add-submit").onclick = (e) => busy(e.target, async () => {
  const text = $("#add-url").value.trim();
  const urls = text.match(/https?:\/\/\S+/g) || [];
  const extras = $("#add-title").value || $("#add-company").value || $("#add-desc").value || $("#add-deadline").value;
  $("#add-results").innerHTML = "";
  if (urls.length <= 1 && (extras || !urls.length)) {
    const body = { url: urls[0] || null, title: $("#add-title").value || null, company: $("#add-company").value || null,
      description: $("#add-desc").value || null, deadline: $("#add-deadline").value || null, analyze: $("#add-analyze").checked };
    const j = await api("/api/jobs/manual", { method: "POST", body });
    $("#add-msg").textContent = j.updated ? "Updated the existing job with this JD ✓" : j.duplicate ? "Already in your pool." : j.fetch_error ? "Added, but couldn't fetch the page (" + j.fetch_error + "). Paste the JD for better scoring." : "Added ✓";
    ["#add-url", "#add-title", "#add-company", "#add-desc", "#add-deadline"].forEach((s) => ($(s).value = ""));
    loadJobs(); openJob(j.id);
    return;
  }
  const r = await api("/api/links", { method: "POST", body: { text } });
  const label = { board: "📋 careers board", job: "💼 job", error: "⚠" };
  $("#add-results").innerHTML = `<div class="box">${r.results.map((x) => `<div>${label[x.kind]} ${
    x.kind === "board" ? `<b>${esc(x.platform)}: ${esc(x.value)}</b> ${x.added ? "added to Sources" : "(already in Sources)"}${x.via ? " · " + esc(x.via) : ""}`
    : x.kind === "job" ? `<a href="#" data-id="${x.id}" class="jl">${esc(x.title)}</a> · ${esc(x.company)} · ${pill(x.eligibility_status)}${x.duplicate ? " (already in pool)" : ""}${x.fetch_error ? ' <small class="muted">page not readable: open it and use the extension\'s Capture</small>' : ""}`
    : `<small>${esc(x.url)}</small> ${esc(x.detail)}`}</div>`).join("")}
    ${r.queued_boards.length ? `<p class="muted">${r.fetching ? "Fetching roles from the new boards now…" : "A fetch is already running; new boards will be included next time."}</p>` : ""}</div>`;
  $$("#add-results a.jl").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); openJob(a.dataset.id); }));
  $("#add-url").value = "";
  $("#add-msg").textContent = "";
  loadJobs();
  if (r.fetching) pollRefresh();
});

// ---------- job drawer ----------
async function openJob(id) {
  const j = (STATE.current = await api("/api/jobs/" + id));
  $("#drawer").hidden = false;
  $("#d-title").textContent = j.title;
  $("#d-sub").innerHTML = `${esc(j.company)} · ${esc(j.location || "")} · <small>${esc(j.source)}${j.posted_at ? " · posted " + esc(j.posted_at) : ""}</small>`;
  const el = j.eligibility || {}, a = j.ats || {}, an = j.analysis;
  $("#d-body").innerHTML = `
    <div class="section actions">
      ${j.url ? `<a href="${esc(j.url)}" target="_blank"><button>Open posting ↗</button></a>` : ""}
      ${j.apply_url && j.apply_url !== j.url ? `<a href="${esc(j.apply_url)}" target="_blank"><button class="primary">Apply ↗</button></a>` : ""}
      <select id="d-status">${STATUS.map((s) => `<option value="${s}" ${s === j.status ? "selected" : ""}>${STATUS_LABEL[s]}</option>`).join("")}</select>
      <label style="display:flex;gap:4px;align-items:center">Deadline <input type="date" id="d-deadline" value="${esc(j.deadline || "")}" style="width:auto"></label>
      <button id="d-del" title="Remove from pool">🗑</button>
    </div>
    ${j.applied_at ? `<p class="muted">Applied ${esc(j.applied_at.slice(0, 10))}</p>` : ""}

    <div class="section"><h4>Eligibility</h4>
      ${pill(j.eligibility_status)} <button id="d-analyze" style="margin-left:8px">🔍 Deep check with Claude</button>
      <ul class="reasons">${(el.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      ${an ? `<div class="box"><b>Claude's read:</b> ${esc(an.summary)}<br>
        <small>Exp: ${an.min_years_experience ?? "?"}${an.max_years_experience ? "-" + an.max_years_experience : "+"} yrs · Batches: ${(an.eligible_graduation_years || []).join(", ") || "not stated"} · Degree: ${(an.degree_levels || []).join("/") || "any"}${an.salary ? " · " + esc(an.salary) : ""}</small>
        ${an.red_flags?.length ? `<div style="color:var(--bad)">⚠ ${an.red_flags.map(esc).join("; ")}</div>` : ""}</div>` : ""}
    </div>

    <div class="section"><h4>Resume match (ATS)</h4>
      <div><span class="score ${scoreCls(a.score)}" style="font-size:22px">${a.score ?? "-"}</span>/100 · ${esc(a.verdict || "")} <small class="muted">(keywords ${a.keyword_score}, format ${a.format_score})</small></div>
      <div class="progress"><div style="width:${a.score || 0}%"></div></div>
      <div class="chips">${(a.matched || []).map((s) => `<span class="chip hit">✓ ${esc(s)}</span>`).join("")}${(a.missing || []).map((s) => `<span class="chip miss">✗ ${esc(s)}</span>`).join("")}</div>
      <details style="margin-top:6px"><summary>Format checks</summary><ul class="checks">${(a.checks || []).map((c) => `<li>${c.ok ? "✅" : "⚠️"} ${esc(c.name)}${c.ok ? "" : ` <small class="muted">${esc(c.tip)}</small>`}</li>`).join("")}</ul></details>
      <div class="box"><b>Your projects ranked for this role</b>${(a.projects || []).length ? (a.projects || []).map((p) => `<div>${esc(p.name)}: <b>${p.relevance}</b> <small class="muted">${p.matched.join(", ")}</small></div>`).join("") : '<div class="muted">Add projects in your Profile.</div>'}</div>
      <button id="d-tailor" class="primary">✨ Tailor resume & rewrite project bullets (Claude)</button>
      <div id="d-tailored">${j.tailored ? renderTailored(j.tailored) : ""}</div>
    </div>

    <div class="section"><h4>Cover letter</h4>
      <button id="d-cover">${j.cover_letter ? "Regenerate" : "Generate"} cover letter</button>
      <div id="d-cover-out">${j.cover_letter ? coverBox(j.cover_letter) : ""}</div>
    </div>

    <div class="section"><h4>Research: salary, tips, interview experiences</h4>
      <div class="links">${(j.research_links || []).map((l) => `<a href="${esc(l.url)}" target="_blank">${esc(l.label)} ↗</a>`).join("")}</div>
      <button id="d-research" style="margin-top:8px">🌐 Summarize Reddit / Glassdoor / Levels with Claude</button>
      <div id="d-research-out" class="md">${j.research ? renderResearch(j.research) : ""}</div>
    </div>

    <div class="section"><h4>Referrals at ${esc(j.company)}</h4><div id="d-refs">Loading…</div></div>

    <div class="section"><h4>Notes</h4><textarea id="d-notes" rows="3" placeholder="Recruiter name, referral asked, OA date…">${esc(j.notes || "")}</textarea>
      <button id="d-notes-save">Save notes</button></div>

    <div class="section"><h4>Job description</h4><div class="jd">${esc(j.description || "No description captured. Open the posting and use the extension's Save job, or paste it below.")}</div>
      <details><summary>Paste / replace JD text</summary><textarea id="d-jd" rows="6"></textarea><button id="d-jd-save">Save JD & rescore</button></details>
    </div>`;

  $("#d-status").onchange = async (e) => { await api("/api/jobs/" + id, { method: "PATCH", body: { status: e.target.value } }); toast("Status → " + STATUS_LABEL[e.target.value]); loadJobs(); };
  $("#d-deadline").onchange = async (e) => { await api("/api/jobs/" + id, { method: "PATCH", body: { deadline: e.target.value || "" } }); toast("Deadline saved"); loadJobs(); };
  $("#d-del").onclick = async () => { if ($("#d-del").dataset.sure) { await api("/api/jobs/" + id, { method: "DELETE" }); closeDrawer(); loadJobs(); } else { $("#d-del").dataset.sure = 1; $("#d-del").textContent = "Click again to delete"; } };
  $("#d-analyze").onclick = (e) => busy(e.target, async () => { await api(`/api/jobs/${id}/analyze`, { method: "POST" }); openJob(id); loadJobs(); });
  $("#d-tailor").onclick = (e) => busy(e.target, async () => { $("#d-tailored").innerHTML = renderTailored(await api(`/api/jobs/${id}/tailor`, { method: "POST" })); bindCopy(); });
  $("#d-cover").onclick = (e) => busy(e.target, async () => { const r = await api(`/api/jobs/${id}/cover-letter`, { method: "POST", body: {} }); $("#d-cover-out").innerHTML = coverBox(r.cover_letter, !r.ai); bindCopy(); });
  $("#d-research").onclick = (e) => busy(e.target, async () => { $("#d-research-out").innerHTML = renderResearch(await api(`/api/jobs/${id}/research`, { method: "POST" })); });
  $("#d-notes-save").onclick = async () => { await api("/api/jobs/" + id, { method: "PATCH", body: { notes: $("#d-notes").value } }); toast("Notes saved"); };
  $("#d-jd-save").onclick = async () => { await api("/api/jobs/" + id, { method: "PATCH", body: { description: $("#d-jd").value } }); openJob(id); loadJobs(); };
  bindCopy();
  loadJobRefs(j);
}
function closeDrawer() { $("#drawer").hidden = true; STATE.current = null; }
$("#d-close").onclick = closeDrawer;
document.addEventListener("keydown", (e) => e.key === "Escape" && closeDrawer());

function coverBox(text, template) {
  return `${template ? '<p class="muted">Template letter (add an API key for a tailored AI letter). Fill the [brackets].</p>' : ""}
    <textarea rows="12" class="copy-src">${esc(text)}</textarea><button class="copy">Copy</button>`;
}
function renderTailored(t) {
  const list = (arr, cls = "") => `<ul class="reasons ${cls}">${(arr || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  return `<div class="box"><h5>Fit ${t.fit_score}/100 · ${esc(t.verdict)}</h5>
    <b>Strengths</b>${list(t.strengths)}<b>Gaps</b>${list(t.gaps)}
    <b>ATS tips</b>${list(t.ats_tips)}
    <b>Missing keywords</b><div class="chips">${(t.missing_keywords || []).map((k) => `<span class="chip miss">${esc(k)}</span>`).join("")}</div></div>
    <div class="box"><h5>Tailored summary</h5><textarea rows="3" class="copy-src">${esc(t.tailored_summary)}</textarea><button class="copy">Copy</button>
    <h5 style="margin-top:8px">Skills section order</h5><textarea rows="2" class="copy-src">${esc((t.skills_to_highlight || []).join(", "))}</textarea><button class="copy">Copy</button></div>
    ${(t.projects || []).map((p) => `<div class="box"><h5>${esc(p.name)}: relevance ${p.relevance}</h5><small class="muted">${esc(p.reason)}</small>
      ${p.tailored_bullets?.length ? `<textarea rows="${Math.min(8, p.tailored_bullets.length * 2 + 1)}" class="copy-src">${esc(p.tailored_bullets.map((b) => "• " + b).join("\n"))}</textarea><button class="copy">Copy bullets</button>` : ""}</div>`).join("")}`;
}
function renderResearch(r) {
  return md(r.markdown || "") + (r.sources?.length ? `<details><summary>${r.sources.length} sources</summary>${r.sources.map((s) => `<div><a href="${esc(s.url)}" target="_blank">${esc(s.title)}</a></div>`).join("")}</details>` : "") + (r.at ? `<small class="muted">Researched ${timeAgo(r.at)}</small>` : "");
}
function md(src) {
  // tiny, safe markdown: escape first, then headings / bullets / bold / links
  let h = esc(src);
  h = h.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank">$1</a>');
  h = h.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  h = h.replace(/^### (.*)$/gm, "<h3>$1</h3>").replace(/^## (.*)$/gm, "<h2>$1</h2>").replace(/^# (.*)$/gm, "<h2>$1</h2>");
  h = h.replace(/^(?:[-*] (.*)(?:\n|$))+/gm, (blk) => "<ul>" + blk.trim().split("\n").map((l) => "<li>" + l.replace(/^[-*] /, "") + "</li>").join("") + "</ul>");
  return h.replace(/\n{2,}/g, "<br><br>");
}
function bindCopy() {
  $$("#drawer button.copy").forEach((b) => (b.onclick = () => { navigator.clipboard.writeText(b.previousElementSibling.value); b.textContent = "Copied ✓"; setTimeout(() => (b.textContent = "Copy"), 1500); }));
}

async function loadJobRefs(j) {
  const r = await api(`/api/jobs/${j.id}/referrals`);
  $("#d-refs").innerHTML = `${r.contacts.length ? r.contacts.map(contactRow).join("") : '<p class="muted">No imported connections at this company yet.</p>'}
    <div class="links" style="margin-top:6px">${r.links.map((l) => `<a href="${esc(l.url)}" target="_blank">${esc(l.label)} ↗</a>`).join("")}</div>
    <details style="margin-top:6px"><summary>+ Track a referral contact</summary>
      <div class="grid2"><input id="rc-name" placeholder="Name"><input id="rc-url" placeholder="LinkedIn URL"><input id="rc-pos" placeholder="Position"></div>
      <button id="rc-add">Add</button></details>`;
  bindContactRows($("#d-refs"));
  $("#rc-add").onclick = async () => { await api("/api/contacts", { method: "POST", body: { name: $("#rc-name").value, url: $("#rc-url").value, position: $("#rc-pos").value, company: j.company, job_id: j.id } }); loadJobRefs(j); };
}
const C_STATUS = { to_contact: "To contact", messaged: "Messaged", replied: "Replied", referred: "Referred ✓", declined: "No response" };
function contactRow(c) {
  return `<div class="contact" data-cid="${c.id}"><b>${esc(c.name)}</b> <small class="muted">${esc(c.position || "")} · ${esc(c.company)}</small>
    ${c.url ? `<a href="${esc(c.url)}" target="_blank">profile ↗</a>` : ""}
    <select class="c-status">${Object.entries(C_STATUS).map(([k, v]) => `<option value="${k}" ${k === c.status ? "selected" : ""}>${v}</option>`).join("")}</select></div>`;
}
function bindContactRows(root) {
  $$(".contact", root).forEach((row) => ($(".c-status", row).onchange = (e) => api("/api/contacts/" + row.dataset.cid, { method: "PATCH", body: { status: e.target.value } }).then(() => toast("Contact updated"))));
}

// ---------- tracker ----------
async function loadTracker() {
  const jobs = await api("/api/jobs?status=saved,applied,oa,interview,offer,rejected&sort=applied&limit=1000");
  const cols = ["saved", "applied", "oa", "interview", "offer", "rejected"];
  $("#board").innerHTML = cols.map((c) => {
    const items = jobs.filter((j) => j.status === c);
    return `<div class="col"><h4>${STATUS_LABEL[c]} <span class="muted">${items.length}</span></h4>
      ${items.map((j) => `<div class="tcard" data-id="${j.id}"><b>${esc(j.title)}</b><small>${esc(j.company)}${j.applied_at ? " · " + j.applied_at.slice(0, 10) : j.deadline ? " · due " + j.deadline : ""}</small></div>`).join("") || '<small class="muted">-</small>'}</div>`;
  }).join("");
  $$(".tcard").forEach((c) => (c.onclick = () => openJob(c.dataset.id)));
  loadStats();
}

// ---------- referrals ----------
async function loadReferrals() {
  const leads = await api("/api/referrals/leads");
  $("#leads").innerHTML = leads.length ? leads.slice(0, 80).map((l) => `<div class="lead">
      <h4>${esc(l.company)} <small class="muted">${l.jobs.length} open role(s) · ${l.contacts.length} connection(s)</small></h4>
      <small>${l.jobs.slice(0, 4).map((j) => `<a href="#" data-id="${j.id}" class="jl">${esc(j.title)}</a>`).join(" · ")}</small>
      ${l.contacts.slice(0, 8).map(contactRow).join("")}
      <div class="links" style="margin-top:6px">${l.links.map((x) => `<a href="${esc(x.url)}" target="_blank">${esc(x.label)} ↗</a>`).join("")}</div></div>`).join("")
    : '<p class="empty">No target companies yet. Fetch or add jobs first.</p>';
  $$("#leads a.jl").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openJob(a.dataset.id); }));
  bindContactRows($("#leads"));
  loadStats();
}
$("#csv-import").onclick = (e) => busy(e.target, async () => {
  const f = $("#csv-file").files[0]; if (!f) return toast("Choose Connections.csv first");
  const fd = new FormData(); fd.append("file", f);
  const r = await api("/api/contacts/import", { method: "POST", body: fd });
  $("#csv-msg").textContent = `Imported ${r.imported} new contacts`; loadReferrals();
});
$("#c-search").addEventListener("input", debounce(async (e) => {
  const q = e.target.value.trim();
  if (!q) return ($("#c-results").innerHTML = "");
  const rows = await api("/api/contacts?q=" + encodeURIComponent(q));
  $("#c-results").innerHTML = rows.map(contactRow).join("") || '<small class="muted">No matches</small>';
  bindContactRows($("#c-results"));
}, 300));

// ---------- profile ----------
const PF_LISTS = {
  education: [["school", "College / University"], ["degree", "Degree (B.Tech, BE…)"], ["major", "Major / branch"], ["start_year", "Start year"], ["end_year", "End year"], ["gpa", "CGPA / %"], ["gpa_scale", "Scale (10 / 4 / 100)"]],
  experience: [["company", "Company"], ["title", "Title"], ["start", "Start (MM/YYYY)"], ["end", "End (or Present)"], ["location", "Location"], ["bullets", "Bullets (one per line)", "lines"]],
  projects: [["name", "Project name"], ["tech", "Tech (comma)", "csv"], ["link", "Link"], ["bullets", "Bullets (one per line)", "lines"]],
  custom_answers: [["match", "If question contains…"], ["answer", "Answer with…", "area"]],
};
const PF_LABELS = { first_name: "First name", last_name: "Last name", phone_country_code: "Phone country code", zip: "PIN / ZIP", date_of_birth: "Date of birth (YYYY-MM-DD)",
  work_authorization: "Authorized to work in the job country?", require_sponsorship: "Need visa sponsorship?", willing_to_relocate: "Willing to relocate?", notice_period: "Notice period",
  current_ctc: "Current CTC", expected_ctc: "Expected CTC", how_did_you_hear: "How did you hear about us", earliest_start_date: "Earliest start date",
  remote_ok: "Open to remote", roles: "Target roles (comma)", locations: "Preferred locations (comma; include Remote)", job_types: "Job types (comma)",
  exclude_title_keywords: "Exclude titles containing (comma)", must_have_keywords: "JD must mention (comma)", max_required_experience: "Hide jobs requiring more than N yrs" };
const lbl = (k) => PF_LABELS[k] || k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

function field(path, value, kind = "text", label) {
  const v = kind === "csv" ? (value || []).join(", ") : kind === "lines" ? (value || []).join("\n") : value ?? "";
  if (kind === "bool") return `<label class="inline"><input type="checkbox" data-path="${path}" data-kind="bool" ${value ? "checked" : ""}> ${esc(label)}</label>`;
  if (kind === "lines" || kind === "area") return `<label>${esc(label)}<textarea rows="3" data-path="${path}" data-kind="${kind}">${esc(v)}</textarea></label>`;
  return `<label>${esc(label)}<input data-path="${path}" data-kind="${kind}" value="${esc(v)}" ${kind === "num" ? 'type="number" step="0.1"' : ""}></label>`;
}
function objSection(title, key, obj, kinds = {}) {
  return `<div class="pf-section"><h3>${title}</h3><div class="grid2">${Object.keys(obj).map((k) => field(`${key}.${k}`, obj[k], kinds[k] || (Array.isArray(obj[k]) ? "csv" : typeof obj[k] === "boolean" ? "bool" : typeof obj[k] === "number" || obj[k] === null && k.startsWith("max") ? "num" : "text"), lbl(k))).join("")}</div></div>`;
}
function listSection(title, key, items) {
  return `<div class="pf-section"><h3>${title}</h3>${(items || []).map((it, i) => `<div class="pf-item"><button class="rm" data-rm="${key}.${i}">✕</button><div class="grid2">
    ${PF_LISTS[key].map(([f, l, kind]) => field(`${key}.${i}.${f}`, it[f], kind || "text", l)).join("")}</div></div>`).join("")}
    <button data-add="${key}">+ Add ${title.toLowerCase().replace(/s$/, "")}</button></div>`;
}
function renderProfile(p) {
  $("#profile-form").innerHTML =
    objSection("Personal details (used for one-click autofill)", "personal", p.personal) +
    `<div class="pf-section"><h3>Eligibility facts</h3><div class="grid2">
      ${field("graduation_year", p.graduation_year, "num", "Graduation year (batch)")}
      ${field("total_experience_years", p.total_experience_years, "num", "Full-time experience (years)")}
      ${field("current_company", p.current_company, "text", "Current company")}
      ${field("current_title", p.current_title, "text", "Current title")}</div>
      ${field("skills", p.skills, "csv", "Skills (comma-separated)")}
      ${field("certifications", p.certifications, "csv", "Certifications (comma)")}
      ${field("summary", p.summary, "area", "Professional summary")}</div>` +
    listSection("Education", "education", p.education) +
    listSection("Experience", "experience", p.experience) +
    listSection("Projects", "projects", p.projects) +
    objSection("Job preferences & filters", "preferences", p.preferences) +
    objSection("Standard application answers", "answers", p.answers) +
    listSection("Custom answers", "custom_answers", p.custom_answers) +
    `<details class="pf-section"><summary>Resume text (extracted, ${(p.resume_text || "").length} chars)</summary>${field("resume_text", p.resume_text, "area", "")}</details>`;
  $$("[data-add]").forEach((b) => (b.onclick = () => { const p2 = collectProfile(); p2[b.dataset.add].push({}); renderProfile((STATE.profile = p2)); }));
  $$("[data-rm]").forEach((b) => (b.onclick = () => { const [k, i] = b.dataset.rm.split("."); const p2 = collectProfile(); p2[k].splice(+i, 1); renderProfile((STATE.profile = p2)); }));
}
function collectProfile() {
  const p = structuredClone(STATE.profile);
  $$("#profile-form [data-path]").forEach((el) => {
    const parts = el.dataset.path.split("."), kind = el.dataset.kind;
    let v = el.value;
    if (kind === "bool") v = el.checked;
    else if (kind === "num") v = v === "" ? null : Number(v);
    else if (kind === "csv") v = v.split(",").map((s) => s.trim()).filter(Boolean);
    else if (kind === "lines") v = v.split("\n").map((s) => s.replace(/^[•\-*]\s*/, "").trim()).filter(Boolean);
    let o = p;
    parts.slice(0, -1).forEach((k) => (o = o[k] ??= {}));
    o[parts.at(-1)] = v;
  });
  return p;
}
async function loadProfile() { renderProfile((STATE.profile = await api("/api/profile"))); }
$("#profile-save").onclick = (e) => busy(e.target, async () => {
  STATE.profile = collectProfile();
  await api("/api/profile", { method: "PUT", body: STATE.profile });
  $("#profile-msg").textContent = "Saved ✓ Re-scoring all jobs in the background…";
});
async function uploadResume(parse, btn) {
  return busy(btn, async () => {
    const f = $("#resume-file").files[0]; if (!f) return toast("Choose a resume file first");
    const fd = new FormData(); fd.append("file", f);
    const r = await api("/api/profile/resume?parse=" + parse, { method: "POST", body: fd });
    $("#resume-msg").textContent = `Uploaded (${r.chars} chars extracted)${r.parsed ? ", profile auto-filled. Review & save." : ""}`;
    renderProfile((STATE.profile = r.profile));
  });
}
$("#resume-upload").onclick = (e) => uploadResume(false, e.target);
$("#resume-parse").onclick = (e) => uploadResume(true, e.target);

// ---------- sources & settings ----------
const SRC_LISTS = [["greenhouse", "Greenhouse"], ["lever", "Lever"], ["ashby", "Ashby"], ["smartrecruiters", "SmartRecruiters"], ["workday", "Workday (full URLs)"], ["keka", "Keka"]];
async function loadSources() {
  const [s, st, rs] = await Promise.all([api("/api/sources"), api("/api/settings"), api("/api/refresh/status")]);
  STATE.sources = s;
  $("#src-lists").innerHTML = SRC_LISTS.map(([k, l]) => `<label>${l}<textarea rows="5" data-src="${k}">${esc((s[k] || []).join("\n"))}</textarea></label>`).join("");
  $("#src-wd-text").value = s.workday_search_text || "";
  $("#src-title").value = (s.title_must_match_any || []).join(", ");
  const q = s.search || {};
  $("#srch-on").checked = !!q.enabled; $("#srch-sites").value = (q.sites || []).join(", "); $("#srch-terms").value = (q.terms || []).join(", ");
  $("#srch-locs").value = (q.locations || []).join(", "); $("#srch-country").value = q.country_indeed || ""; $("#srch-hours").value = q.hours_old || 72; $("#srch-n").value = q.results_per_site || 25;
  $("#e-user").value = st.email_user || ""; $("#e-pass").value = st.email_app_password || ""; $("#e-label").value = st.email_label || "JobPilot";
  $("#e-mins").value = st.email_poll_minutes || 5; $("#e-host").value = st.email_imap_host || "imap.gmail.com"; $("#e-on").checked = !!st.email_enabled;
  loadEmailStatus();
  $("#s-skip").checked = st.skip_ineligible_on_fetch !== false; $("#s-screen").checked = !!st.ai_screen_on_fetch; $("#s-screen-max").value = st.ai_screen_max_per_run || 20;
  $("#s-provider").value = st.ai_provider || "auto"; $("#s-groq").value = st.groq_api_key || ""; $("#s-groq-model").value = st.groq_model || "";
  const who = (p) => (p ? (p === "groq" ? "Groq" : "Claude") : "—");
  const r = st.routing || {};
  $("#routing").innerHTML = `Current routing: screening <b>${who(r.screen)}</b> · deep check <b>${who(r.analyze)}</b> · tailoring <b>${who(r.tailor)}</b> · cover letters <b>${who(r.cover)}</b> · form answers <b>${who(r.answer)}</b> · resume parsing <b>${who(r.parse_resume)}</b> · web research <b>${who(r.research)}</b>`;
  api("/api/skipped").then((rows) => ($("#skipped-list").textContent = rows.length ? rows.map((x) => `${x.title} · ${x.company}\n   ↳ ${x.reason}`).join("\n") : "None yet."));
  $("#s-key").value = st.anthropic_api_key || ""; $("#s-model").value = st.model; $("#s-hours").value = st.refresh_hours; $("#s-est").value = st.estimate_deadline_days; $("#s-auto").checked = !!st.auto_refresh;
  renderLog(rs);
}
function renderLog(rs) {
  const runs = (rs.recent_runs || []).map((r) => `${r.started_at.slice(0, 16).replace("T", " ")}  ${r.source.padEnd(28)} ${String(r.found).padStart(4)} found ${String(r.new).padStart(4)} new ${r.error ? " ⚠ " + r.error : ""}`);
  $("#fetch-log").textContent = [...(rs.log || []), "", "Recent runs:", ...runs].join("\n");
}
const csv = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);
$("#sources-save").onclick = (e) => busy(e.target, async () => {
  const s = STATE.sources;
  $$("[data-src]").forEach((t) => (s[t.dataset.src] = t.value.split("\n").map((x) => x.trim()).filter(Boolean)));
  s.workday_search_text = $("#src-wd-text").value; s.title_must_match_any = csv($("#src-title").value);
  s.search = { ...s.search, enabled: $("#srch-on").checked, sites: csv($("#srch-sites").value), terms: csv($("#srch-terms").value), locations: csv($("#srch-locs").value),
    country_indeed: $("#srch-country").value, hours_old: +$("#srch-hours").value, results_per_site: +$("#srch-n").value };
  await api("/api/sources", { method: "PUT", body: s });
  $("#sources-msg").textContent = "Saved ✓";
});
const settingsBody = () => ({ anthropic_api_key: $("#s-key").value.trim(), model: $("#s-model").value.trim(), refresh_hours: +$("#s-hours").value,
  estimate_deadline_days: +$("#s-est").value, auto_refresh: $("#s-auto").checked, ai_provider: $("#s-provider").value,
  groq_api_key: $("#s-groq").value.trim(), groq_model: $("#s-groq-model").value.trim() });
$("#settings-save").onclick = (e) => busy(e.target, async () => {
  await api("/api/settings", { method: "PUT", body: settingsBody() });
  $("#settings-msg").textContent = "Saved ✓"; loadSources(); loadStats();
});
$("#s-groq-load").onclick = (e) => busy(e.target, async () => {
  await api("/api/settings", { method: "PUT", body: settingsBody() });
  const r = await api("/api/ai/groq-models", { method: "POST" });
  $("#groq-models").innerHTML = r.models.map((m) => `<option value="${esc(m)}">`).join("");
  if (!r.models.includes($("#s-groq-model").value)) $("#s-groq-model").value = r.models.find((m) => /gpt-oss-120b|llama-3\.3-70b/.test(m)) || r.models[0] || "";
  await api("/api/settings", { method: "PUT", body: settingsBody() });
  $("#settings-msg").textContent = `✓ Groq key works: ${r.models.length} models available, using ${$("#s-groq-model").value}`; loadSources(); loadStats();
});
const saveScreening = () => api("/api/settings", { method: "PUT", body: { skip_ineligible_on_fetch: $("#s-skip").checked, ai_screen_on_fetch: $("#s-screen").checked, ai_screen_max_per_run: +$("#s-screen-max").value || 20 } });
["#s-skip", "#s-screen", "#s-screen-max"].forEach((s) => $(s).addEventListener("change", () => saveScreening().then(() => toast("Screening settings saved"))));
$("#s-screen-now").onclick = (e) => busy(e.target, async () => {
  await saveScreening();
  await api("/api/ai/screen?limit=" + (+$("#s-screen-max").value || 20), { method: "POST" });
  $("#screen-msg").textContent = "Screening in the background. Results appear in the fetch log below and in the job pool.";
});

// ---------- email alerts ----------
async function loadEmailStatus() {
  const es = await api("/api/email/status");
  const last = es.last_result ? `Last check ${timeAgo(es.last_poll)}: ${es.last_result.emails} new email(s), ${es.last_result.jobs_new} new job(s).` : "";
  $("#e-recent").innerHTML = (es.error ? `<div style="color:var(--bad)">⚠ ${esc(es.error)}</div>` : "") + esc(last) +
    (es.recent.length ? "<br>" + es.recent.slice(0, 5).map((m) => `${esc(m.processed_at.slice(0, 16).replace("T", " "))} · ${esc(m.subject)} → ${m.jobs_found} jobs (${m.jobs_new} new)`).join("<br>") : "");
}
const saveEmail = () => api("/api/settings", { method: "PUT", body: { email_user: $("#e-user").value.trim(), email_app_password: $("#e-pass").value.trim(),
  email_label: $("#e-label").value.trim() || "JobPilot", email_poll_minutes: +$("#e-mins").value || 5, email_imap_host: $("#e-host").value.trim() || "imap.gmail.com", email_enabled: $("#e-on").checked } });
$("#e-save").onclick = (e) => busy(e.target, async () => { await saveEmail(); $("#e-msg").textContent = "Saved ✓"; });
$("#e-test").onclick = (e) => busy(e.target, async () => { await saveEmail(); const r = await api("/api/email/test", { method: "POST" }); $("#e-msg").textContent = (r.ok ? "✓ " : "⚠ ") + r.detail; });
$("#e-poll").onclick = (e) => busy(e.target, async () => { await saveEmail(); const r = await api("/api/email/poll", { method: "POST" }); $("#e-msg").textContent = `Read ${r.emails} new email(s): ${r.jobs_found} job links, ${r.jobs_new} added.`; loadEmailStatus(); loadStats(); });

// ---------- refresh ----------
$("#btn-refresh").onclick = async () => {
  try { if (window.Notification && Notification.permission === "default") Notification.requestPermission(); } catch {}
  await api("/api/refresh", { method: "POST" });
  pollRefresh();
};
async function pollRefresh() {
  $("#btn-refresh").disabled = true;
  const rs = await api("/api/refresh/status");
  $("#refresh-state").textContent = rs.running ? (rs.log.at(-1) || "Fetching…").slice(9, 70) : "";
  if (!$("#tab-sources").hidden) renderLog(rs);
  if (rs.running) return setTimeout(pollRefresh, 2000);
  $("#btn-refresh").disabled = false;
  toast(`Fetch complete: ${rs.last_new} new jobs`);
  await loadJobs();
  const s = STATE.stats;
  if (s.new_eligible && window.Notification && Notification.permission === "granted") new Notification("JobPilot", { body: `${s.new_eligible} new jobs you're eligible for` });
}

// ---------- boot ----------
(async () => {
  // Deep links: #tab=tracker, #job=<id> (used for screenshots and sharing a view)
  const hash = new URLSearchParams(location.hash.slice(1));
  let tab = "jobs";
  try { tab = localStorage.getItem("jp-tab") || "jobs"; } catch {}
  showTab(hash.get("tab") || tab);
  if (hash.get("job")) openJob(hash.get("job")).catch(() => {});
  const s = await api("/api/refresh/status");
  if (s.running) pollRefresh();
  setInterval(loadStats, 60000);
})();
