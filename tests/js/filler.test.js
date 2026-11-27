// Runs extension/filler.js against Greenhouse-, Lever- and Workday-style forms in jsdom.
// Usage: cd tests/js && npm install && npm test
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");

const filler = fs.readFileSync(path.join(__dirname, "../../extension/filler.js"), "utf8");

const FORM = `
<form>
 <div class="field"><label for="first_name">First Name *</label><input id="first_name" name="job_application[first_name]" required></div>
 <div class="field"><label for="last_name">Last Name *</label><input id="last_name"></div>
 <div class="field"><label for="email">Email *</label><input id="email" type="email"></div>
 <div class="field"><label for="phone">Phone</label><input id="phone"></div>
 <div class="field"><label for="resume">Resume/CV</label><input id="resume" type="file"></div>
 <div class="field"><label for="li">LinkedIn Profile</label><input id="li"></div>
 <div class="field"><label for="web">Website</label><input id="web"></div>
 <div class="field"><label for="spons">Will you now or in the future require sponsorship for employment visa status?</label>
   <select id="spons"><option value="">Select...</option><option value="1">Yes</option><option value="0">No</option></select></div>
 <div class="field"><label for="hear">How did you hear about this job?</label><select id="hear"><option></option><option>Company website</option><option>LinkedIn</option></select></div>
 <div class="field"><label for="notice">What is your notice period?</label><input id="notice"></div>
 <div class="field"><label for="why">Why do you want to work at Acme?</label><textarea id="why"></textarea></div>
 <div class="field"><label for="school">School</label><input id="school"></div>
 <div class="field"><label for="degree">Degree</label><select id="degree"><option>--</option><option>Bachelor's Degree</option><option>Master's Degree</option></select></div>
 <div class="field"><label for="gy">Graduation year</label><input id="gy" type="number"></div>
 <div class="application-question"><div class="application-label">Full name</div><div class="application-field"><input id="lever_name" name="name"></div></div>
 <div data-automation-id="formField-city"><label>City</label><input id="wd_city" data-automation-id="city"></div>
 <div data-automation-id="formField-postalCode"><label>Postal Code</label><input id="wd_zip" data-automation-id="postalCode"></div>
 <fieldset><legend>Are you legally authorized to work in India?</legend><label><input type="radio" name="auth" value="y">Yes</label><label><input type="radio" name="auth" value="n">No</label></fieldset>
 <fieldset><legend>Gender</legend><label><input type="radio" name="g" value="m">Male</label><label><input type="radio" name="g" value="f">Female</label><label><input type="radio" name="g" value="x">Decline to self identify</label></fieldset>
 <div class="field"><label for="emc">Emergency contact name</label><input id="emc"></div>
 <div class="field"><label for="pre">Existing value</label><input id="pre" value="keep me"></div>
</form>`;

const PROFILE = {
  fields: { first_name: "Test", last_name: "Candidate", full_name: "Test Candidate", email: "test@example.com", phone: "+91 9000000000",
    phone_national: "9000000000", linkedin: "https://linkedin.com/in/test", website: "https://github.com/test", require_sponsorship: "No",
    how_did_you_hear: "LinkedIn", notice_period: "Immediate", school: "Test University", degree: "B.Tech", grad_year: "2027",
    city: "Bengaluru", zip: "560001", work_authorization: "Yes", gender: "Female" },
  custom_answers: [], has_resume: true,
};

const dom = new JSDOM(FORM, { runScripts: "outside-only" });
const w = dom.window;
Object.defineProperty(w.HTMLElement.prototype, "innerText", { get() { return this.textContent; } });
w.HTMLElement.prototype.getBoundingClientRect = () => ({ width: 100, height: 20 });
w.CSS = { escape: (s) => s };
w.DataTransfer = class { constructor() { const files = []; this.items = { add: (f) => files.push(f) }; this.files = files; } };
Object.defineProperty(w.HTMLInputElement.prototype, "files", { configurable: true, get() { return this._f || []; }, set(v) { this._f = v; } });
w.chrome = { runtime: { sendMessage: (msg, cb) => {
  if (msg.type === "profile") return cb({ ok: true, data: PROFILE });
  if (msg.type === "resume") return cb({ ok: true, data: { name: "resume.pdf", type: "application/pdf", b64: Buffer.from("%PDF-1.4").toString("base64") } });
  cb({ ok: true, data: { found: false } });
} } };
w.eval(filler);

(async () => {
  const r = await w.__jobpilotFill();
  const $ = (id) => w.document.getElementById(id);
  const sel = (id) => $(id).options[$(id).selectedIndex].text;
  assert.equal($("first_name").value, "Test");
  assert.equal($("last_name").value, "Candidate");
  assert.equal($("email").value, "test@example.com");
  assert.equal($("phone").value, "+91 9000000000");
  assert.equal($("resume").files[0].name, "resume.pdf");
  assert.equal($("li").value, "https://linkedin.com/in/test");
  assert.equal($("web").value, "https://github.com/test");
  assert.equal(sel("spons"), "No");
  assert.equal(sel("hear"), "LinkedIn");
  assert.equal($("notice").value, "Immediate");
  assert.equal($("school").value, "Test University");
  assert.equal(sel("degree"), "Bachelor's Degree");   // B.Tech -> bachelor synonym
  assert.equal($("gy").value, "2027");
  assert.equal($("lever_name").value, "Test Candidate"); // Lever question block
  assert.equal($("wd_city").value, "Bengaluru");         // Workday automation ids
  assert.equal($("wd_zip").value, "560001");
  assert.equal(w.document.querySelector("input[name=auth]:checked").value, "y");
  assert.equal(w.document.querySelector("input[name=g]:checked").value, "f");
  assert.equal($("why").value, "");                     // open questions are left for the AI button
  assert.equal($("emc").value, "");                     // never fill someone else's name
  assert.equal($("pre").value, "keep me");              // never overwrite
  assert.equal(r.filled, 18);
  assert.equal(r.missing, 0);
  console.log(`filler: ${r.filled} fields filled, all assertions passed`);
})().catch((e) => { console.error(e); process.exit(1); });
