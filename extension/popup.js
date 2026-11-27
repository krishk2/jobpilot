const $ = (s) => document.querySelector(s);
const send = (msg) => new Promise((res) => chrome.runtime.sendMessage(msg, (r) => res(r || { ok: false, error: chrome.runtime.lastError?.message })));
const msg = (t) => ($("#msg").textContent = t);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let tab, match;

async function init() {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const { server } = await chrome.storage.local.get("server");
  $("#server").value = server || "";
  const ping = await send({ type: "ping" });
  if (!ping.ok) {
    $("#conn").textContent = "offline";
    msg("JobPilot server isn't running. Start it with run.bat (or python -m jobpilot).");
    document.querySelectorAll("button:not(#dash)").forEach((b) => (b.disabled = true));
    return;
  }
  $("#conn").textContent = `${ping.data.new_eligible} new eligible`;
  const m = await send({ type: "matchUrl", url: tab.url });
  if (m.ok && m.data.found) {
    match = m.data;
    $("#job").innerHTML = `<div class="job"><b>${esc(match.title)}</b><br>${esc(match.company)}
      <span class="pill ${match.eligibility_status}">${match.eligibility_status === "ineligible" ? "not eligible" : esc(match.eligibility_status)}</span>
      · ATS ${match.ats_score ?? "-"} · ${match.deadline ? "due " + esc(match.deadline) : ""}<br><span class="muted">Status: ${esc(match.status)}</span></div>`;
    $("#save").hidden = true;
    $("#capture").hidden = !!match.has_description;
    $("#applied").hidden = match.status === "applied";
    $("#cover").hidden = false;
  }
}

$("#fill").onclick = async () => {
  msg("Filling…");
  const r = await send({ type: "fill", tabId: tab.id });
  if (!r.ok) return msg("⚠ " + r.error);
  const frames = r.data.filter((x) => x.filled || x.missing || x.error);
  const filled = frames.reduce((a, f) => a + (f.filled || 0), 0), missing = frames.reduce((a, f) => a + (f.missing || 0), 0);
  const err = frames.find((f) => f.error);
  msg(err ? "⚠ " + err.error : `Filled ${filled} field(s) (green).${missing ? `\n${missing} required field(s) need you (orange).` : ""}\nReview before submitting. Multi-step forms (Workday): run again on each step.`);
};

$("#ai").onclick = async () => {
  msg("Writing answers with Claude…");
  await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ["filler.js"] });
  const res = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, func: () => window.__jobpilotAI && window.__jobpilotAI() });
  const out = res.map((x) => x.result).filter(Boolean);
  const err = out.find((o) => o.error);
  msg(err ? "⚠ " + err.error : `Answered ${out.reduce((a, o) => a + (o.answered || 0), 0)} question(s). Edit them to sound like you!`);
};

$("#capture").onclick = () => $("#save").onclick();
$("#save").onclick = async () => {
  msg("Saving & analyzing…");
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: () => ({ page_html: document.documentElement.outerHTML.slice(0, 1500000), page_text: document.body.innerText.slice(0, 20000) }),
  });
  const r = await send({ type: "saveJob", url: tab.url, ...result });
  if (!r.ok) return msg("⚠ " + r.error);
  msg(r.data.updated ? `Job description captured · ${r.data.eligibility_status} · ATS ${r.data.ats_score}` : r.data.duplicate ? "Already in your pool." : `Saved "${r.data.title}" · ${r.data.eligibility_status} · ATS ${r.data.ats_score}`);
  init();
};

$("#applied").onclick = async () => {
  const r = await send({ type: "setStatus", id: match.id, status: "applied" });
  msg(r.ok ? "Marked as applied ✓" : "⚠ " + r.error);
  $("#applied").hidden = r.ok;
};

$("#cover").onclick = async () => {
  msg("Getting cover letter…");
  let text;
  if (match.has_cover_letter) {
    const j = await send({ type: "job", id: match.id });
    text = j.ok && j.data.cover_letter;
  }
  if (!text) {
    const r = await send({ type: "coverLetter", id: match.id });
    if (!r.ok) return msg("⚠ " + r.error);
    text = r.data.cover_letter;
  }
  await navigator.clipboard.writeText(text);
  msg("Cover letter copied to clipboard ✓ (Autofill also puts it into cover-letter boxes.)");
};

$("#dash").onclick = async () => {
  const { server } = await chrome.storage.local.get("server");
  chrome.tabs.create({ url: server || "http://127.0.0.1:8765" });
};
$("#server").onchange = (e) => chrome.storage.local.set({ server: e.target.value.trim().replace(/\/$/, "") });

init();
