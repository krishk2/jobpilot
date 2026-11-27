# JobPilot

[![CI](https://github.com/krishk2/jobpilot/actions/workflows/ci.yml/badge.svg)](https://github.com/krishk2/jobpilot/actions/workflows/ci.yml)

**An AI job-search agent for students and new grads.** It pulls roles from 10+ sources, reads every job description to decide whether you're actually eligible (experience, graduation batch, level, location), drops the ones you aren't, sorts the rest by deadline, scores your resume against each one, and fills application forms in one click.

**Live demo:** _(link added after the Render deploy)_. It uses a made-up candidate and sample jobs, with AI calls switched off. &nbsp; [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/krishk2/jobpilot)

| Job pool, sorted by deadline | One job: eligibility, resume match, tailoring |
|---|---|
| ![Job pool](docs/screenshots/pool.png) | ![Job detail](docs/screenshots/job.png) |
| **Application tracker** | **Referral leads from your LinkedIn network** |
| ![Tracker](docs/screenshots/tracker.png) | ![Referrals](docs/screenshots/referrals.png) |

## Why

Job hunting as a fresher means checking LinkedIn, Naukri, Workday and a dozen company sites by hand, opening every posting to find out it needs "3+ years" or is "for 2025 graduates only", losing track of deadlines, and typing the same details into every form. JobPilot automates that loop and runs on your own machine, so your resume, contacts and keys never leave it.

## How it works

```mermaid
flowchart LR
  subgraph Sources
    B["Career boards<br/>Greenhouse · Lever · Ashby<br/>SmartRecruiters · Workday · Keka"]
    A["Job sites<br/>LinkedIn · Indeed · Naukri<br/>Glassdoor (JobSpy)"]
    E["Job-alert emails<br/>Gmail label over IMAP"]
    L["Pasted links<br/>jobs or whole careers pages"]
  end
  B & A & E & L --> N["Normalize + dedupe"]
  N --> R["Eligibility rules<br/>experience · batch · level<br/>students-only · location"]
  R -->|clearly ineligible| S[("Skipped,<br/>with reasons")]
  R -->|eligible / maybe| DB[("SQLite job pool")]
  DB --> AI["LLM screening of 'maybe' jobs<br/>structured outputs<br/>Groq (free) or Claude"]
  AI --> DB
  DB --> UI["Dashboard<br/>deadline sort · ATS score<br/>tailoring · tracker · referrals"]
  DB --> X["Chrome extension<br/>one-click autofill · save job"]
```

**Eligibility engine.** Rules run first because they're free and instant. They read the JD for experience requirements ("3+ years", "Experience: 4-6 Yrs", where the strictest stated requirement wins), eligible batches ("intended for 2026 and 2025 graduates only", "class of 2027", "YOP 2026", while ignoring years like "since 2010"), level-II+ titles (SDE II, Engineer 2), students-only internships, and remote roles tied to foreign cities. Clearly ineligible jobs are never stored. The ones the rules can't decide go to an LLM that returns a schema-validated `JDAnalysis` (Pydantic), and those answers override the regex guesses.

**AI routing.** Each task goes to the cheapest provider that does it well. Groq (free tier) handles screening, resume parsing and short form answers. Claude handles resume tailoring, cover letters and web research (which needs its web-search tool). The Groq client validates JSON against the schema, repairs invalid output once, retries on 429s using the server's `retry-after`, and switches to a current model if the configured one has been retired.

**Autofill.** The extension matches each form field by its label, `aria-*` attributes, name, Workday `data-automation-id`, or the question text around it. It sets values through the native setter so React forms notice the change, picks the closest option in selects and radios (B.Tech → "Bachelor's Degree"), attaches the resume file, and never overwrites a value that's already there.

## Tests

```bash
pip install -r requirements.txt pytest && pytest          # 71 tests: eligibility, ATS, parsers, AI routing (mocked), API, demo
cd tests/js && npm install && npm test                    # extension autofill on Greenhouse/Lever/Workday-style forms (jsdom)
```

CI runs both on every push. No test touches the network or needs an API key.

## Run the public demo yourself

```bash
JOBPILOT_DEMO=1 JOBPILOT_DATA=/tmp/jobpilot-demo uvicorn jobpilot.main:app --port 8000
```

Demo mode loads fictional data on each start and refuses every write except status changes, so it's safe on a public URL. `render.yaml` deploys it on Render's free tier.

## Quick start (Windows)

1. Double-click **`run.bat`**. The first run creates a virtualenv and installs the dependencies. The dashboard then opens at http://127.0.0.1:8765.
2. **Profile** tab: upload your resume. With an API key, use **Upload & auto-fill profile**, then review the fields and click **Save**. Make sure **graduation year**, **experience (years)**, **preferred locations** and **projects** are set, because eligibility and project ranking depend on them.
3. **Sources & settings** tab:
   - Add the companies you care about (Greenhouse / Lever / Ashby / SmartRecruiters / Keka slugs, Workday URLs).
   - Set your LinkedIn/Indeed/Naukri search terms and locations.
   - Paste an Anthropic API key (console.anthropic.com) to turn on the AI features.
4. Click **↻ Fetch new jobs**. After that it re-fetches automatically every 6 hours (configurable) while JobPilot is running.
5. Install the browser extension (below).

Manual alternative: `pip install -r requirements.txt` then `python -m jobpilot`.

## Install the extension (Chrome / Edge / Brave)

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder.
3. Pin **JobPilot** to the toolbar.

On any application page, open the popup:

| Button | What it does |
|---|---|
| ⚡ **Autofill this page** (Alt+Shift+F) | Fills name, contact, links, education, CTC, notice period, sponsorship and work-authorization answers, EEO questions and your custom answers, and attaches your resume. Filled fields turn **green**. Required fields it couldn't fill turn **orange**. It never overwrites values that are already there. On multi-step forms (Workday), run it on each step. |
| ✨ **AI-answer open questions** | Uses Claude to write answers to "Why do you want to join us?"-style boxes from your profile and the JD. |
| ➕ **Save this job** | Adds the open page (LinkedIn, Workday, Naukri, a company site, anything) to your pool. It reads the page's structured job data, including the deadline (`validThrough`) when the page has one. |
| ✅ **Mark as applied** / 📝 **Copy cover letter** | Shown when the page matches a job already in your pool. |

The extension also polls every 30 minutes. It shows a **badge and a desktop notification** when new jobs you're eligible for appear.

## Eligibility screening (what gets into your pool)

Every fetched job is checked against your profile **before it's saved**. Clearly ineligible jobs are skipped, and the reasons are listed under Sources & settings → *Jobs skipped as not eligible*. A job is skipped when it:
- needs more experience than you have ("3+ years", "Experience: 4-6 Yrs", "minimum 2 years")
- targets other batches ("intended for 2026 and 2025 graduates only", "batch 2024/2025", "class of 2027", "YOP 2026")
- has a level-II+ title (SDE II, Engineer 2, Level 3), or is a senior/lead/manager role
- is students-only ("currently pursuing…") and you've already graduated
- is outside your preferred locations, including "remote" roles tied to US/UK/EU cities

Jobs the rules can't decide are kept as **maybe**. Turn on **AI screening** to have Groq (free) or Claude read those descriptions after each fetch. Editing your profile clears the skip list, so everything is re-checked on the next fetch. Internship searches are included by default ("software engineer intern", "sde intern").

## Add jobs by link

**+ Add job** accepts any number of links, one per line:
- **Single postings** (LinkedIn, Naukri, Workday, Greenhouse, company sites) go into the pool.
- **Careers boards** (`boards.greenhouse.io/x`, `jobs.lever.co/x`, `jobs.ashbyhq.com/x`, a Workday site, `x.keka.com/careers`, `jobs.smartrecruiters.com/X`) are added to Sources, and all their roles are fetched and filtered immediately.
- **A company's own careers page** is checked for an embedded Greenhouse, Lever, Ashby, Workday or Keka board, which is then added. Pages that build their job list with JavaScript can't be read this way. Use the extension's **Save job** on a specific posting instead.

## AI providers: Groq (free) and Claude

| Task | Auto mode uses |
|---|---|
| Screening "maybe" jobs, 🔍 Deep check, resume → profile, short form answers | **Groq** if you have a key, else Claude |
| ✨ Tailoring bullets, cover letters | **Claude** if you have a key, else Groq |
| 🌐 Web research (Reddit/Glassdoor summary) | **Claude only** (needs web search); the research links work without it |

Get a free Groq key at console.groq.com/keys, paste it in **Sources & settings → AI providers**, and click **Test key & load models**. Groq's free tier allows a limited number of tokens per minute and per day. JobPilot keeps prompts short, spaces screening calls about 8 s apart, and stops screening for that run if the daily quota runs out.

## Job-alert emails → pool (LinkedIn, Naukri, Indeed, Glassdoor, Workday alerts)

Nothing gets forwarded. A Gmail filter labels the alert emails, and JobPilot reads that one label **read-only** every 5 minutes.

1. **Gmail filter**: open a LinkedIn job-alert email → **⋮ → Filter messages like this** → **Create filter** → **Apply the label** → new label `JobPilot` (optionally **Skip the Inbox**) → tick **Also apply to matching conversations**. Repeat for each alert sender you want (Naukri, Indeed, a company's Workday alerts…).
2. **App Password**: turn on 2-Step Verification, then go to `myaccount.google.com/apppasswords` and create one. It's a separate 16-character password, revocable anytime. Never use your real Google password.
3. **Sources & settings → Job-alert emails**: enter your address and the App Password → **Test connection** → tick **Enabled** → **Save**.

Each job link in the email is added with the title, company and location from the email. Naukri, Workday and Greenhouse pages are also fetched for the full description and deadline. LinkedIn, Indeed and Glassdoor block automated page loads, so for those, open the job and click **📥 Capture full job description** in the extension. That fills in the JD and real deadline and re-scores eligibility/ATS.

**Tip for Workday:** most companies' Workday career sites have **"Create job alert"**. Point those at the same label and new Workday postings arrive with no scraping.

Other providers (Outlook, Zoho…): change the IMAP server and folder name. The App Password is stored in plain text in `data/settings.json` on your machine only.

## What each feature uses

| Feature | How |
|---|---|
| Job discovery | Public JSON feeds of **Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka**, plus **LinkedIn, Indeed, Naukri, Glassdoor, Google Jobs** via the open-source [JobSpy](https://github.com/speedyapply/JobSpy) scraper. Duplicates across sites are merged. |
| Your own finds | **+ Add job** (paste a link or the JD) or the extension's **Save job**. |
| Deadlines | Uses the board's stated deadline, else a deadline found in the JD ("last date to apply…"), else your manual date, else an estimate (posted + 30 days, shown in grey with `~`). The pool sorts by soonest deadline. |
| Eligibility | Rules applied to the JD: years of experience, eligible batches/graduation years, degree, seniority words in the title, preferred locations. **🔍 Deep check with Claude** reads the JD properly and also flags red flags such as service bonds. |
| ATS check | Instant offline score: weighted JD keyword coverage + resume hygiene checks (sections, length, quantified bullets, links), with matched and missing keywords. |
| Project fit | Every project is ranked against the JD. **✨ Tailor** (Claude) gives a fit score, gaps, ATS tips, and rewritten bullets for your top projects. It is instructed never to invent facts and uses `[X]` placeholders for unknown numbers. |
| Cover letter | Written by Claude from the JD and your profile, or a template without a key. |
| Research | One-click links (Reddit, Glassdoor, AmbitionBox, Levels.fyi, Blind, LeetCode Discuss, GfG), plus **🌐 Summarize** (Claude with web search): salary range, interview rounds, tips from people who got in, red flags, with sources. |
| Referrals | Import LinkedIn **Connections.csv** (LinkedIn → Settings → Data privacy → Get a copy of your data → Connections). JobPilot matches your connections to target companies, ranks companies by how many connections you have there, and gives LinkedIn searches for 2nd-degree connections, recruiters, and recent "hiring"/"referral" posts. Each contact gets a status (to contact → messaged → referred). |
| Application tracker | **Applications** tab: Saved → Applied → Online test → Interviewing → Offer / Rejected, with applied dates and notes. |

AI features use `claude-opus-5-5` by default (change it in Settings). Without a key, everything except Deep check, Tailor, AI research and AI answers still works.

## Notes and limits

- **Workday** sometimes rate-limits automated requests (HTTP 429). It shows in the fetch log and the next refresh retries. For Workday jobs you find in your browser, **Save job** in the extension always works.
- **LinkedIn** search is rate-limited by LinkedIn. Keep *results per site* around 25 or fewer and the refresh interval at 4 hours or more.
- **Keka**: add the tenant from `https://<tenant>.keka.com/careers`.
- Finding a company's board: open their careers page. A URL like `boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>` or `<tenant>.wdN.myworkdayjobs.com/<Site>` tells you which slug to add.
- Autofill handles standard inputs, selects, radios and file uploads. Custom JavaScript dropdowns (some Workday pickers) may still need a click from you. Always review the form before you submit.
- The server only listens on 127.0.0.1. It rejects requests with a foreign `Host` header (DNS rebinding) and any write without the `X-JobPilot` header, so other websites can't drive it.

## Project layout

```
jobpilot/              FastAPI server (python -m jobpilot)
  sources/             board fetchers, JobSpy search, email alerts, link classifier, URL import, refresh pipeline
  eligibility.py       rule-based eligibility engine
  ats.py               ATS keyword scoring, resume hygiene checks, project ranking
  llm.py               AI tasks + provider routing (Claude / Groq)
  groq_client.py       Groq client: JSON-schema validation, retries, model fallback
  referrals.py         LinkedIn connections import + lead matching
  demo.py              public demo mode (fictional data, write allowlist)
  static/              dashboard (vanilla JS)
extension/             Chrome MV3 extension (autofill, save job, alerts)
tests/                 pytest suite + tests/js (extension autofill, jsdom)
data/                  your profile, settings, SQLite DB, resume (created on first run, git-ignored)
```
