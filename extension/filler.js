// Injected into every frame of the active tab on demand. Defines window.__jobpilotFill / __jobpilotAI.
(() => {
  if (window.__jobpilotLoaded) return;
  window.__jobpilotLoaded = true;

  const send = (msg) => new Promise((res) => chrome.runtime.sendMessage(msg, (r) => res(r || { ok: false, error: chrome.runtime.lastError?.message })));
  const norm = (s) => String(s || "").toLowerCase().replace(/['’]s\b/g, "").replace(/[_\-:*]+/g, " ").replace(/\s+/g, " ").trim();

  // Ordered: specific before generic. [key, include-regex, exclude-regex?]
  const RULES = [
    ["email", /e ?mail/, /confirm|referr|recruiter|manager/],
    ["first_name", /first name|given name|\bfname\b|firstname|preferred name/, /referr|emergency/],
    ["last_name", /last name|surname|family name|\blname\b|lastname/, /referr|emergency/],
    ["__skip", /middle name/],
    ["phone_country_code", /country code|phone code|dial code|country phone/],
    ["phone", /phone|mobile|contact number|telephone|\bcell\b|whatsapp/, /referr|emergency|extension|type/],
    ["linkedin", /linkedin/],
    ["github", /github/],
    ["leetcode", /leetcode/],
    ["website", /portfolio|personal (web)?site|website|blog|other url|\burl\b/],
    ["address", /address line 1|street|^address|\baddress\b/, /e ?mail|ip address|line 2/],
    ["zip", /\bzip\b|postal|pin ?code|pincode/],
    ["city", /\bcity\b|\btown\b|^location\b|current location|where are you (currently )?(based|located)/],
    ["state", /\bstate\b|province|region/, /statement|united states/],
    ["country", /\bcountry\b|country of residence/, /code|citizenship/],
    ["notice_period", /notice period|notice/],
    ["current_ctc", /current (ctc|salary|compensation|pay|package)|present (ctc|salary)/],
    ["expected_ctc", /expected (ctc|salary|compensation|pay|package)|salary expectation|desired (salary|compensation)|compensation expectation/],
    ["total_experience_years", /years of (relevant |work |professional )?experience|total experience|experience in years|how many years/],
    ["current_company", /current (company|employer|organi[sz]ation)|present employer|most recent (company|employer)/],
    ["current_title", /current (title|role|designation|position)|job title|most recent (title|role)/],
    ["school", /school|university|college|institution/, /high school|secondary/],
    ["degree", /\bdegree\b|qualification|education level/],
    ["major", /\bmajor\b|field of study|discipline|branch|speciali[sz]ation|area of study/],
    ["gpa", /\bc?gpa\b|grade point|percentage|\bmarks\b|\bscore\b/, /test|assessment/],
    ["grad_year", /graduation (year|date)|year of (passing|graduation)|passing year|passout|batch|grad year|expected graduation|end year|completion year/],
    ["require_sponsorship", /sponsor/],
    ["work_authorization", /authori[sz]ed to work|work authori[sz]ation|legally (eligible|authori[sz]ed|permitted)|right to work|eligible to work/],
    ["willing_to_relocate", /relocat/],
    ["how_did_you_hear", /how did you (hear|find|learn)|hear about|where did you (hear|find)|source of (application|referral)/],
    ["earliest_start_date", /start date|available to start|availability to (start|join)|joining date|date of joining|when can you (start|join)/],
    ["date_of_birth", /date of birth|\bdob\b|birth ?date/],
    ["gender", /\bgender\b|\bsex\b/],
    ["pronouns", /pronoun/],
    ["disability", /disabilit/],
    ["veteran", /veteran/],
    ["ethnicity", /\brace\b|ethnic/],
    ["nationality", /nationality|citizenship/],
    ["full_name", /full name|legal name|your name|candidate name|^name\b|\bname$/, /company|school|university|referr|user ?name|first|last|middle|manager|emergency|file/],
    ["skills", /\bskills\b/],
  ];

  function visible(el) {
    if (el.disabled || el.readOnly) return false;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (el.type === "file") return true; // file inputs are often visually hidden behind a button
    return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none";
  }

  function labelOf(el) {
    const bits = [];
    if (el.id) {
      try { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) bits.push(l.innerText); } catch {}
    }
    const wrap = el.closest("label"); if (wrap) bits.push(wrap.innerText);
    (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean).forEach((i) => { const n = document.getElementById(i); if (n) bits.push(n.innerText); });
    return bits.join(" | ");
  }

  function questionOf(el) {
    // Nearest container holding exactly this one field (or one radio group): take its label/legend text.
    let p = el.parentElement;
    for (let i = 0; i < 6 && p && p !== document.body; i++, p = p.parentElement) {
      const fields = [...p.querySelectorAll("input:not([type=hidden]), select, textarea")].filter((f) => f.type !== "radio" || f.name !== el.name);
      if (fields.length > (el.type === "radio" || el.type === "checkbox" ? 0 : 1)) break;
      const q = p.querySelector("legend, label, [data-automation-id=formLabel], .application-label, .label, [class*=question], [class*=Label], h3, h4, span[id]");
      if (q && !q.contains(el) && q.innerText?.trim()) return q.innerText;
    }
    return "";
  }

  function describe(el) {
    const attrs = ["aria-label", "placeholder", "name", "id", "data-automation-id", "autocomplete", "title"].map((a) => el.getAttribute(a)).filter(Boolean);
    return { primary: norm(labelOf(el) + " " + (el.type === "radio" ? "" : questionOf(el))), attrs: norm(attrs.join(" ")) };
  }

  function matchKey(desc) {
    for (const text of [desc.primary, desc.attrs]) {
      if (!text) continue;
      for (const [key, inc, exc] of RULES) if (inc.test(text) && !(exc && exc.test(text))) return key;
    }
    return null;
  }

  function setValue(el, v) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    el.focus();
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
    for (const t of ["input", "change"]) el.dispatchEvent(new Event(t, { bubbles: true }));
    el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true }));
    el.blur();
  }

  const DEGREE_SYNONYMS = [
    [/\b(b\.? ?tech|b\.? ?e|b\.? ?s|b\.? ?sc|bca|bachelor\w*|undergrad\w*)\b/, "bachelor"],
    [/\b(m\.? ?tech|m\.? ?e|m\.? ?s|m\.? ?sc|mca|mba|master\w*)\b/, "master"],
    [/\b(ph\.? ?d|doctor\w*)\b/, "doctorate phd"],
  ];

  function bestOption(options, value) {
    // options: [{text, el}] → pick the closest match to the profile value
    const v0 = norm(value);
    if (!v0) return null;
    let best = null, bestScore = 0;
    const alts = [v0, ...DEGREE_SYNONYMS.filter(([rx]) => rx.test(v0)).map(([, s]) => s)];
    for (const v of alts) {
      const [o, s] = scoreOptions(options, v);
      if (s > bestScore) { best = o; bestScore = s; }
    }
    return bestScore >= 35 ? best : null;
  }

  function scoreOptions(options, v) {
    const yes = /^(yes|y|true)$/.test(v), no = /^(no|n|false)$/.test(v);
    let best = null, bestScore = 0;
    for (const o of options) {
      const t = norm(o.text);
      if (!t || /^(select|choose|please select|--)/.test(t)) continue;
      let s = 0;
      if (t === v) s = 100;
      else if (yes && /^yes\b/.test(t)) s = 90;
      else if (no && /^no\b/.test(t)) s = 90;
      else if (t.includes(v) || v.includes(t)) s = 60 + Math.min(t.length, v.length) / Math.max(t.length, v.length) * 30;
      else {
        const vt = new Set(v.split(" ")), tt = t.split(" ");
        const overlap = tt.filter((w) => w.length > 2 && vt.has(w)).length;
        s = overlap ? 20 + (overlap / tt.length) * 30 : 0;
      }
      if (s > bestScore) { bestScore = s; best = o; }
    }
    return [best, bestScore];
  }

  const mark = (el, color) => { el.style.outline = `2px solid ${color}`; el.style.outlineOffset = "1px"; };

  async function fillFile(el, cache) {
    if (el.files && el.files.length) return false;
    if (!cache.resume) {
      const r = await send({ type: "resume" });
      if (!r.ok) return false;
      cache.resume = r.data;
    }
    const { b64, name, type } = cache.resume;
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const dt = new DataTransfer();
    dt.items.add(new File([bytes], name, { type }));
    el.files = dt.files;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  window.__jobpilotFill = async function () {
    const pr = await send({ type: "profile" });
    if (!pr.ok) return { frame: location.host, error: pr.error };
    const { fields, custom_answers, has_resume } = pr.data;
    const cache = {};
    let filled = 0;
    const missing = [];
    let coverLetter = null;
    const isCover = (d) => /cover ?letter|motivation letter/.test(d.primary + " " + d.attrs);

    // Text-ish inputs, textareas, selects
    const els = [...document.querySelectorAll("input, textarea, select")].filter((el) => !["hidden", "submit", "button", "reset", "password", "search", "image", "checkbox", "radio"].includes(el.type) && visible(el));
    for (const el of els) {
      const d = describe(el);
      if (el.type === "file") {
        if (has_resume && /resume|\bcv\b|curriculum/.test(d.primary + " " + d.attrs) && !isCover(d)) {
          if (await fillFile(el, cache)) { filled++; mark(el.closest("div") || el, "#12805c"); }
        }
        continue;
      }
      if (el.tagName !== "SELECT" && el.value && el.value.trim()) continue; // never overwrite
      let value = null;
      if (isCover(d) && el.tagName === "TEXTAREA") {
        if (coverLetter === null) {
          const m = await send({ type: "matchUrl", url: location.href });
          coverLetter = "";
          if (m.ok && m.data.found && m.data.has_cover_letter) {
            const j = await send({ type: "job", id: m.data.id });
            coverLetter = (j.ok && j.data.cover_letter) || "";
          }
        }
        value = coverLetter || null;
      } else {
        const key = matchKey(d);
        if (key && key !== "__skip") value = fields[key];
        if (!value) {
          const ca = custom_answers.find((c) => (d.primary + " " + d.attrs).includes(norm(c.match)));
          if (ca) value = ca.answer;
        }
        if (key === "phone" && fields.phone_country_code && /country|code/.test(d.primary)) value = fields.phone_country_code;
        if (key === "phone" && el.closest("div")?.querySelector("select, [class*=flag], [class*=country]")) value = fields.phone_national || value;
        if (el.type === "date" && value && !/^\d{4}-\d{2}-\d{2}$/.test(value)) value = null;
        if (el.type === "number" && value) value = String(value).replace(/[^\d.]/g, "");
      }
      if (value === null || value === undefined || value === "") {
        if ((el.required || el.getAttribute("aria-required") === "true") && !(el.value || "").trim()) missing.push(el);
        continue;
      }
      if (el.tagName === "SELECT") {
        if (el.selectedIndex > 0 && el.value) continue;
        const o = bestOption([...el.options].map((op) => ({ text: op.text, el: op })), value);
        if (!o) { missing.push(el); continue; }
        setValue(el, o.el.value);
      } else {
        setValue(el, String(value));
      }
      filled++;
      mark(el, "#12805c");
    }

    // Radio groups (Yes/No questions, gender, EEO…)
    const groups = {};
    document.querySelectorAll("input[type=radio]").forEach((r) => { if (r.name && visible(r)) (groups[r.name] ||= []).push(r); });
    for (const radios of Object.values(groups)) {
      if (radios.some((r) => r.checked)) continue;
      const fs = radios[0].closest("fieldset");
      const q = norm((fs?.querySelector("legend")?.innerText || "") + " " + questionOf(radios[0]) + " " + (radios[0].getAttribute("aria-label") || ""));
      const key = matchKey({ primary: q, attrs: norm(radios[0].name) });
      let value = key && key !== "__skip" ? fields[key] : null;
      if (!value) value = custom_answers.find((c) => q.includes(norm(c.match)))?.answer;
      if (!value) continue;
      const o = bestOption(radios.map((r) => ({ text: labelOf(r) || r.value, el: r })), value);
      if (o) { o.el.click(); filled++; mark(o.el.closest("label") || o.el, "#12805c"); }
    }

    missing.forEach((el) => mark(el, "#f79009"));
    return { frame: location.host, filled, missing: missing.length };
  };

  // Fill empty, long-form questions ("Why do you want to join us?") with Claude-written answers.
  window.__jobpilotAI = async function () {
    const areas = [...document.querySelectorAll("textarea, input[type=text]")].filter((el) => visible(el) && !el.value.trim());
    let n = 0;
    for (const el of areas) {
      const d = describe(el);
      const q = (labelOf(el) || questionOf(el) || el.getAttribute("aria-label") || el.placeholder || "").trim();
      if (q.length < 15 || matchKey(d) || /cover ?letter/.test(norm(q))) continue;
      if (el.tagName !== "TEXTAREA" && !/\?|why|describe|tell us|explain/i.test(q)) continue;
      mark(el, "#3b5bdb");
      const r = await send({ type: "answer", question: q, url: location.href, max_words: el.tagName === "TEXTAREA" ? 150 : 30 });
      if (r.ok && r.data.answer) { setValue(el, r.data.answer); n++; mark(el, "#12805c"); } else if (!r.ok) return { frame: location.host, error: r.error, answered: n };
    }
    return { frame: location.host, answered: n };
  };
})();
