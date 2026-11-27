// JobPilot extension service worker: the only part that talks to the local server.
const DEFAULT_SERVER = "http://127.0.0.1:8765";

async function server() {
  const { server } = await chrome.storage.local.get("server");
  return server || DEFAULT_SERVER;
}

async function api(path, opts = {}) {
  const o = { ...opts, headers: { "X-JobPilot": "1", ...(opts.headers || {}) } };
  if (o.body && typeof o.body !== "string") { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.body); }
  const r = await fetch((await server()) + path, o);
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(d.detail || r.statusText);
  }
  return r;
}

async function resumeAsBase64() {
  const r = await api("/api/profile/resume/file");
  const blob = await r.blob();
  const name = (r.headers.get("content-disposition") || "").match(/filename="?([^";]+)"?/)?.[1] || "resume.pdf";
  const buf = new Uint8Array(await blob.arrayBuffer());
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return { name, type: blob.type || "application/pdf", b64: btoa(bin) };
}

const handlers = {
  ping: async () => (await api("/api/stats")).json(),
  profile: async () => (await api("/api/autofill/profile")).json(),
  resume: resumeAsBase64,
  matchUrl: async ({ url }) => (await api("/api/jobs/match-url", { method: "POST", body: { url } })).json(),
  saveJob: async ({ url, page_html, page_text, title }) =>
    (await api("/api/jobs/manual", { method: "POST", body: { url, page_html, page_text, title: null, analyze: true } })).json(),
  setStatus: async ({ id, status }) => (await api(`/api/jobs/${id}`, { method: "PATCH", body: { status } })).json(),
  coverLetter: async ({ id }) => (await api(`/api/jobs/${id}/cover-letter`, { method: "POST", body: {} })).json(),
  job: async ({ id }) => (await api(`/api/jobs/${id}`)).json(),
  answer: async ({ question, url, max_words }) => (await api("/api/autofill/answer", { method: "POST", body: { question, url, max_words } })).json(),
};

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  const h = handlers[msg?.type];
  if (!h) return false;
  h(msg).then((data) => reply({ ok: true, data }), (e) => reply({ ok: false, error: e.message || String(e) }));
  return true; // async
});

// Keyboard shortcut → autofill current tab
chrome.commands.onCommand.addListener(async (cmd) => {
  if (cmd !== "autofill") return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab) await runFiller(tab.id);
});

async function runFiller(tabId) {
  await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: ["filler.js"] });
  const res = await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: () => window.__jobpilotFill && window.__jobpilotFill() });
  return res.map((r) => r.result).filter(Boolean);
}
handlers.fill = async ({ tabId }) => runFiller(tabId);

// New-job alerts: poll the local server every 30 min, badge + notification for new eligible jobs.
chrome.runtime.onInstalled.addListener(() => chrome.alarms.create("poll", { periodInMinutes: 30 }));
chrome.runtime.onStartup.addListener(() => chrome.alarms.create("poll", { periodInMinutes: 30 }));
chrome.alarms.onAlarm.addListener(async (a) => {
  if (a.name !== "poll") return;
  try {
    const s = await (await api("/api/stats")).json();
    const n = s.new_eligible || 0;
    chrome.action.setBadgeText({ text: n ? String(n) : "" });
    chrome.action.setBadgeBackgroundColor({ color: "#3b5bdb" });
    const { lastNotified = 0 } = await chrome.storage.local.get("lastNotified");
    if (n > lastNotified) {
      chrome.notifications.create({ type: "basic", iconUrl: "icon.png", title: "JobPilot", message: `${n} new jobs you're eligible for. ${s.due_this_week} closing this week.` });
    }
    await chrome.storage.local.set({ lastNotified: n });
  } catch { chrome.action.setBadgeText({ text: "" }); }
});
chrome.notifications.onClicked.addListener(async () => chrome.tabs.create({ url: await server() }));
