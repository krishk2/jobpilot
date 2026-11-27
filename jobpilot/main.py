"""JobPilot local server. Run: python -m jobpilot  (then open http://127.0.0.1:8765)"""
from __future__ import annotations

import io
import re
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ats, config, db, demo, eligibility, groq_client, llm, referrals, research, sources
from .sources import email_alerts, links
from .sources.url_import import build_manual_job, parse_html
from .util import now_iso

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app):
    if demo.DEMO:
        demo.seed()
        threading.Thread(target=sources.refresh_all, daemon=True).start()  # show live fetching + filtering once
    threading.Thread(target=_scheduler, daemon=True).start()
    threading.Thread(target=_email_scheduler, daemon=True).start()
    yield


app = FastAPI(title="JobPilot", lifespan=lifespan)
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Block DNS-rebinding (Host check) and cross-site form posts (custom header forces a CORS
    # preflight, which we never approve). The extension and our own UI both send the header.
    host = (request.headers.get("host") or "").split(":")[0]
    if host not in ALLOWED_HOSTS and not demo.DEMO:  # the public demo has no private data to protect
        return JSONResponse({"detail": "forbidden host"}, status_code=403)
    writing = request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS")
    if writing and request.headers.get("x-jobpilot") != "1":
        return JSONResponse({"detail": "missing X-JobPilot header"}, status_code=403)
    if writing and demo.DEMO and not demo.write_allowed(request.method, request.url.path):
        return JSONResponse({"detail": f"Disabled in the public demo. Run JobPilot locally for the full app: {demo.REPO_URL}"}, status_code=403)
    return await call_next(request)


@app.exception_handler(llm.LLMError)
async def llm_err(_, exc: llm.LLMError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


def _job_or_404(jid: str) -> dict:
    j = db.get_job(jid)
    if not j:
        raise HTTPException(404, "job not found")
    return j


# ---------------- config ----------------
@app.get("/api/profile")
def get_profile():
    return config.load("profile")


@app.put("/api/profile")
def put_profile(body: dict[str, Any]):
    config.save("profile", body)
    threading.Thread(target=sources.rescore_all, daemon=True).start()
    return {"ok": True}


def _extract_text(name: str, raw: bytes) -> str:
    low = name.lower()
    if low.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    if low.endswith(".docx"):
        xml = zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode("utf8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml)
    return raw.decode("utf8", "ignore")


@app.post("/api/profile/resume")
async def upload_resume(file: UploadFile = File(...), parse: bool = False):
    raw = await file.read()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "resume.pdf")
    for old in config.RESUME_DIR.iterdir():
        old.unlink()
    (config.RESUME_DIR / safe).write_bytes(raw)
    text = _extract_text(safe, raw)
    prof = config.load("profile")
    prof["resume_file"], prof["resume_text"] = safe, text
    parsed = None
    if parse:
        parsed = llm.parse_resume(text)
        prof = _merge_parsed(prof, parsed)
    config.save("profile", prof)
    threading.Thread(target=sources.rescore_all, daemon=True).start()
    return {"ok": True, "chars": len(text), "parsed": bool(parsed), "profile": prof}


def _merge_parsed(prof: dict, parsed: dict) -> dict:
    """Fill blank profile fields from the parsed resume; never overwrite what the user typed."""
    for k, v in parsed["personal"].items():
        if v and not prof["personal"].get(k):
            prof["personal"][k] = v
    for k in ("education", "experience", "projects"):
        if parsed.get(k) and not any(any(str(x).strip() for x in e.values() if not isinstance(x, list)) for e in prof.get(k, [])):
            prof[k] = parsed[k]
    for k in ("skills", "certifications"):
        prof[k] = list(dict.fromkeys([*prof.get(k, []), *parsed.get(k, [])]))
    for k in ("graduation_year", "current_company", "current_title", "summary"):
        if parsed.get(k) and not prof.get(k):
            prof[k] = parsed[k]
    if not prof.get("total_experience_years"):
        prof["total_experience_years"] = parsed.get("total_experience_years", 0)
    return prof


@app.get("/api/profile/resume/file")
def resume_file():
    prof = config.load("profile")
    p = config.RESUME_DIR / (prof.get("resume_file") or "_none_")
    if not prof.get("resume_file") or not p.exists():
        raise HTTPException(404, "no resume uploaded")
    return FileResponse(p, filename=p.name)


@app.get("/api/sources")
def get_sources():
    return config.load("sources")


@app.put("/api/sources")
def put_sources(body: dict[str, Any]):
    config.save("sources", body)
    return {"ok": True}


@app.get("/api/settings")
def get_settings():
    s = config.load("settings")
    key = s.get("anthropic_api_key") or ""
    pw = s.get("email_app_password") or ""
    gk = s.get("groq_api_key") or ""
    return {**s, "anthropic_api_key": (key[:10] + "…" + key[-4:]) if key else "",
            "email_app_password": "••••…" if pw else "", "groq_api_key": (gk[:6] + "…" + gk[-4:]) if gk else "",
            "llm_available": llm.available(), "claude_available": llm.claude_available(), "groq_available": groq_client.available(),
            "routing": {t: llm.provider_for(t) for t in ("screen", "analyze", "tailor", "cover", "answer", "parse_resume", "research")}}


@app.put("/api/settings")
def put_settings(body: dict[str, Any]):
    s = config.load("settings")
    if "…" in str(body.get("anthropic_api_key", "")):
        body["anthropic_api_key"] = s.get("anthropic_api_key", "")  # masked value sent back unchanged
    if "…" in str(body.get("email_app_password", "")):
        body["email_app_password"] = s.get("email_app_password", "")
    if "…" in str(body.get("groq_api_key", "")):
        body["groq_api_key"] = s.get("groq_api_key", "")
    s.update({k: v for k, v in body.items() if k in config.DEFAULT_SETTINGS})
    config.save("settings", s)
    return {"ok": True}


# ---------------- refresh ----------------
@app.post("/api/refresh")
def refresh(only: Optional[str] = None):
    if sources.STATE["running"]:
        return {"started": False, "detail": "already running"}
    if demo.DEMO and sources.STATE["last_run"] and time.time() - _ts(sources.STATE["last_run"]) < 600:
        raise HTTPException(429, "The demo fetches at most every 10 minutes.")
    threading.Thread(target=sources.refresh_all, args=(only,), daemon=True).start()
    return {"started": True}


@app.get("/api/refresh/status")
def refresh_status():
    return {**sources.STATE, "recent_runs": db.query("SELECT * FROM runs ORDER BY id DESC LIMIT 30")}


# ---------------- jobs ----------------
LIST_COLS = "id, source, company, title, location, url, apply_url, posted_at, deadline, deadline_source, salary, employment_type, remote, status, eligibility_status, ats_score, is_new, manual, applied_at, first_seen, notes"


@app.get("/api/jobs")
def list_jobs(status: str = "", eligibility_status: str = "", q: str = "", sort: str = "deadline", source: str = "", limit: int = 500):
    where, args = [], []
    if status:
        sts = status.split(",")
        where.append(f"status IN ({','.join('?' * len(sts))})")
        args += sts
    if eligibility_status:
        es = eligibility_status.split(",")
        where.append(f"eligibility_status IN ({','.join('?' * len(es))})")
        args += es
    if source:
        where.append("source = ?")
        args.append(source)
    if q:
        where.append("(title LIKE ? OR company LIKE ? OR location LIKE ?)")
        args += [f"%{q}%"] * 3
    order = {
        "deadline": "CASE WHEN deadline IS NULL THEN 1 ELSE 0 END, CASE WHEN deadline < date('now') THEN 1 ELSE 0 END, deadline ASC",
        "posted": "posted_at DESC", "ats": "ats_score DESC", "new": "first_seen DESC", "applied": "applied_at DESC",
    }.get(sort, "deadline ASC")
    sql = f"SELECT {LIST_COLS} FROM jobs {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY {order} LIMIT ?"
    return db.query(sql, [*args, limit])


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    j = _job_or_404(jid)
    if j.get("is_new"):
        db.update_job(jid, is_new=0)
    j["research_links"] = research.links(j, config.load("profile"))
    return j


class JobPatch(BaseModel):
    status: Optional[str] = None
    deadline: Optional[str] = None
    notes: Optional[str] = None
    title: Optional[str] = None
    company: Optional[str] = None
    description: Optional[str] = None


STATUSES = {"new", "saved", "applied", "oa", "interview", "offer", "rejected", "skipped"}


@app.patch("/api/jobs/{jid}")
def patch_job(jid: str, body: JobPatch):
    j = _job_or_404(jid)
    upd = body.model_dump(exclude_none=True)
    if demo.DEMO:  # visitors share one demo: no free-text edits
        upd = {k: v for k, v in upd.items() if k in ("status", "deadline")}
    if "status" in upd:
        if upd["status"] not in STATUSES:
            raise HTTPException(400, f"status must be one of {sorted(STATUSES)}")
        if upd["status"] == "applied" and not j.get("applied_at"):
            upd["applied_at"] = now_iso()
    if "deadline" in upd:
        upd["deadline_source"] = "manual" if upd["deadline"] else None
        upd["deadline"] = upd["deadline"] or None
    db.update_job(jid, **upd, is_new=0)
    if "description" in upd or "title" in upd:
        _rescore(jid)
    return db.get_job(jid)


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    db.execute("DELETE FROM jobs WHERE id=?", (jid,))
    return {"ok": True}


def _rescore(jid: str) -> dict:
    j = db.get_job(jid)
    prof = config.load("profile")
    el, sc = eligibility.check(prof, j), ats.score(prof, j)
    db.update_job(jid, eligibility=el, eligibility_status=el["status"], ats=sc, ats_score=sc["score"])
    return db.get_job(jid)


class ManualJob(BaseModel):
    url: Optional[str] = None
    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    deadline: Optional[str] = None
    page_text: Optional[str] = None
    page_html: Optional[str] = None
    analyze: bool = False


@app.post("/api/jobs/manual")
def add_manual(body: ManualJob):
    if not (body.url or body.description or body.page_text):
        raise HTTPException(400, "Give a URL or paste the job description")
    if body.url:
        existing = _find_by_url(body.url)
        if existing:
            # e.g. imported from an alert email without a JD: fill it in from the page the extension sent
            if not (existing.get("description") or "").strip() and (body.page_html or body.page_text or body.description):
                parsed = parse_html(body.url, body.page_html) if body.page_html else {}
                desc = body.description or parsed.get("description") or (body.page_text or "")[:20000]
                upd = {"description": desc}
                for k in ("title", "company", "location", "salary", "employment_type", "posted_at"):
                    if parsed.get(k) and not existing.get(k):
                        upd[k] = parsed[k]
                if parsed.get("deadline") and existing.get("deadline_source") in (None, "estimated"):
                    upd.update(deadline=parsed["deadline"], deadline_source="source")
                db.update_job(existing["id"], **upd)
                return {**_rescore(existing["id"]), "duplicate": True, "updated": True}
            return {**existing, "duplicate": True}
    job = build_manual_job(body.url, body.model_dump(exclude={"url", "analyze"}))
    fetch_error = job.pop("_fetch_error", None)
    prof, settings = config.load("profile"), config.load("settings")
    if body.analyze and llm.available("analyze") and job.get("description"):
        job["analysis"] = llm.analyze_jd(job)
        a = job["analysis"]
        for k_job, k_a in (("title", "title"), ("company", "company"), ("location", "location"), ("salary", "salary")):
            if a.get(k_a) and (not job.get(k_job) or job[k_job] == "Untitled role"):
                job[k_job] = a[k_a]
        if a.get("application_deadline") and not job.get("deadline"):
            job["deadline"], job["deadline_source"] = a["application_deadline"], "extracted"
    sources.enrich(job, prof, settings)
    db.upsert_job(job)
    return {**db.get_job(job["id"]), "fetch_error": fetch_error}


def _find_by_url(url: str) -> dict | None:
    u = url.split("?")[0].split("#")[0].rstrip("/")
    if not u:
        return None
    rows = db.query("SELECT id, url, apply_url FROM jobs WHERE url LIKE ? OR apply_url LIKE ? LIMIT 1", (f"{u}%", f"{u}%"))
    if not rows:
        # e.g. Workday .../job/X/apply/autofillWithResume → .../job/X
        base = re.sub(r"/(apply|application)(/.*)?$", "", u)
        if base != u:
            rows = db.query("SELECT id FROM jobs WHERE url LIKE ? OR apply_url LIKE ? LIMIT 1", (f"{base}%", f"{base}%"))
    return db.get_job(rows[0]["id"]) if rows else None


class UrlBody(BaseModel):
    url: str


@app.post("/api/jobs/match-url")
def match_url(body: UrlBody):
    j = _find_by_url(body.url)
    if not j:
        return {"found": False}
    return {"found": True, "id": j["id"], "title": j["title"], "company": j["company"], "status": j["status"],
            "eligibility_status": j["eligibility_status"], "ats_score": j["ats_score"], "deadline": j["deadline"], "has_cover_letter": bool(j.get("cover_letter")),
            "has_description": bool((j.get("description") or "").strip())}


# ---------------- AI + analysis per job ----------------
@app.post("/api/jobs/{jid}/analyze")
def analyze(jid: str):
    j = _job_or_404(jid)
    a = llm.analyze_jd(j)
    upd: dict[str, Any] = {"analysis": a}
    if a.get("application_deadline") and j.get("deadline_source") in (None, "estimated"):
        upd.update(deadline=a["application_deadline"], deadline_source="extracted")
    if a.get("salary") and not j.get("salary"):
        upd["salary"] = a["salary"]
    db.update_job(jid, **upd)
    return _rescore(jid)


@app.post("/api/jobs/{jid}/tailor")
def tailor(jid: str):
    j = _job_or_404(jid)
    prof = config.load("profile")
    t = llm.tailor(prof, j, ats.resume_text(prof))
    db.update_job(jid, tailored=t)
    return t


class CoverBody(BaseModel):
    tone: str = "professional, warm, concise"


@app.post("/api/jobs/{jid}/cover-letter")
def cover(jid: str, body: CoverBody = CoverBody()):
    j = _job_or_404(jid)
    prof = config.load("profile")
    if llm.available():
        text = llm.cover_letter(prof, j, body.tone)
    else:
        text = _template_cover_letter(prof, j)
    db.update_job(jid, cover_letter=text)
    return {"cover_letter": text, "ai": llm.available()}


def _template_cover_letter(prof: dict, j: dict) -> str:
    p = prof["personal"]
    sc = j.get("ats") or ats.score(prof, j)
    top = [x["name"] for x in sc.get("projects", [])[:2]]
    skills = ", ".join(sc.get("matched", [])[:6]) or ", ".join(prof.get("skills", [])[:6])
    edu = (prof.get("education") or [{}])[0]
    return (
        f"Dear {j.get('company')} Hiring Team,\n\n"
        f"I'm excited to apply for the {j.get('title')} role. As a {edu.get('degree', '')} {edu.get('major', '')} graduate"
        f"{' from ' + edu['school'] if edu.get('school') else ''}, I've been building with {skills}, which map directly to what this role needs.\n\n"
        + (f"Most relevant to this position, I built {' and '.join(top)}. [Add one line on impact for each.]\n\n" if top else "")
        + f"I'd love to bring this energy to {j.get('company')} and would welcome the chance to discuss how I can contribute.\n\n"
        f"Best regards,\n{p.get('first_name', '')} {p.get('last_name', '')}\n{p.get('email', '')} | {p.get('phone', '')}"
    )


@app.post("/api/jobs/{jid}/research")
def do_research(jid: str):
    j = _job_or_404(jid)
    r = {**llm.research(j), "at": now_iso()}
    db.update_job(jid, research=r)
    return r


@app.get("/api/jobs/{jid}/referrals")
def job_referrals(jid: str):
    return referrals.for_company(_job_or_404(jid)["company"])


# ---------------- referrals / contacts ----------------
@app.post("/api/contacts/import")
async def import_contacts(file: UploadFile = File(...)):
    return {"imported": referrals.import_linkedin_csv(await file.read())}


@app.get("/api/contacts")
def list_contacts(q: str = ""):
    if q:
        return db.query("SELECT * FROM contacts WHERE name LIKE ? OR company LIKE ? ORDER BY company LIMIT 500", (f"%{q}%", f"%{q}%"))
    return db.query("SELECT * FROM contacts WHERE source='manual' OR status!='to_contact' ORDER BY id DESC LIMIT 500")


class Contact(BaseModel):
    name: str
    company: str = ""
    position: str = ""
    url: str = ""
    email: str = ""
    status: str = "to_contact"
    notes: str = ""
    job_id: Optional[str] = None


@app.post("/api/contacts")
def add_contact(c: Contact):
    cid = db.execute("INSERT INTO contacts (name, company, position, url, email, source, status, notes, job_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (c.name, c.company, c.position, c.url, c.email, "manual", c.status, c.notes, c.job_id, now_iso()))
    return {"id": cid}


@app.patch("/api/contacts/{cid}")
def patch_contact(cid: int, body: dict[str, Any]):
    allowed = {k: v for k, v in body.items() if k in ("status", "notes", "position", "company", "url", "email", "job_id")}
    if allowed:
        db.execute(f"UPDATE contacts SET {', '.join(f'{k}=?' for k in allowed)} WHERE id=?", [*allowed.values(), cid])
    return {"ok": True}


@app.delete("/api/contacts/{cid}")
def delete_contact(cid: int):
    db.execute("DELETE FROM contacts WHERE id=?", (cid,))
    return {"ok": True}


@app.get("/api/referrals/leads")
def referral_leads():
    return referrals.leads()


# ---------------- paste links (jobs or whole careers pages) ----------------
class LinksBody(BaseModel):
    text: str


@app.post("/api/links")
def add_links(body: LinksBody):
    urls = list(dict.fromkeys(u.rstrip(").,;") for u in re.findall(r"https?://[^\s<>\"']+", body.text)))
    if not urls:
        raise HTTPException(400, "No links found. Paste one or more https:// links.")
    settings = config.load("settings")
    analyze = bool(settings.get("ai_screen_on_fetch")) and llm.available("screen")
    results, boards = [], []
    for url in urls[:50]:
        c = links.classify(url)
        try:
            if c["kind"] == "page":
                final, html = links.fetch_page(url)
                found = links.find_embedded_boards(html)
                if '"JobPosting"' in html or "'JobPosting'" in html:
                    c = {"kind": "job", "page_html": html}
                elif found:
                    for platform, value in found:
                        added = links.add_board(platform, value)
                        boards.append(links.source_task_name(platform, value))
                        results.append({"url": url, "kind": "board", "platform": platform, "value": value, "added": added, "via": "embedded on page"})
                    continue
                else:
                    results.append({"url": url, "kind": "error", "detail": "No job posting or known job board found on this page. Use + Add job and paste the JD."})
                    continue
            if c["kind"] == "board":
                added = links.add_board(c["platform"], c["value"])
                boards.append(links.source_task_name(c["platform"], c["value"]))
                results.append({"url": url, "kind": "board", "platform": c["platform"], "value": c["value"], "added": added})
            else:
                j = add_manual(ManualJob(url=url, page_html=c.get("page_html"), analyze=analyze))
                results.append({"url": url, "kind": "job", "id": j["id"], "title": j["title"], "company": j["company"],
                                "eligibility_status": j.get("eligibility_status"), "duplicate": bool(j.get("duplicate")), "fetch_error": j.get("fetch_error")})
        except Exception as e:
            results.append({"url": url, "kind": "error", "detail": f"{type(e).__name__}: {str(e)[:160]}"})
    fetching = False
    if boards and not sources.STATE["running"]:
        threading.Thread(target=sources.refresh_all, args=(boards,), daemon=True).start()
        fetching = True
    return {"results": results, "fetching": fetching, "queued_boards": boards}


@app.get("/api/skipped")
def skipped_jobs(limit: int = 100):
    return db.query("SELECT * FROM skipped ORDER BY at DESC LIMIT ?", (limit,))


# ---------------- AI providers ----------------
@app.post("/api/ai/groq-models")
def groq_models():
    try:
        return {"models": groq_client.list_models(), "current": config.load("settings").get("groq_model")}
    except groq_client.GroqError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"Couldn't reach Groq: {type(e).__name__}")


@app.post("/api/ai/screen")
def screen_now(limit: int = 20):
    if not llm.available("screen"):
        raise HTTPException(400, "Add a Groq or Claude key first.")
    threading.Thread(target=sources.ai_screen, args=(limit,), daemon=True).start()
    return {"started": True}


# ---------------- email alerts ----------------
@app.post("/api/email/test")
def email_test():
    return email_alerts.test_connection()


@app.post("/api/email/poll")
def email_poll():
    try:
        return email_alerts.poll(sources._log)
    except Exception as e:
        email_alerts.STATE["error"] = str(e)
        raise HTTPException(400, str(e))


@app.get("/api/email/status")
def email_status():
    return {**email_alerts.STATE, "recent": db.query("SELECT * FROM emails ORDER BY processed_at DESC LIMIT 20")}


# ---------------- stats ----------------
@app.get("/api/health")
def health():
    return {"ok": True, "demo": demo.DEMO}


@app.get("/api/stats")
def stats():
    by_status = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
    by_elig = {r["eligibility_status"]: r["n"] for r in db.query("SELECT eligibility_status, COUNT(*) n FROM jobs WHERE status IN ('new','saved') GROUP BY eligibility_status")}
    soon = db.query("SELECT COUNT(*) n FROM jobs WHERE status IN ('new','saved') AND eligibility_status!='ineligible' AND deadline BETWEEN date('now') AND date('now','+7 day')")[0]["n"]
    new_elig = db.query("SELECT COUNT(*) n FROM jobs WHERE is_new=1 AND eligibility_status='eligible'")[0]["n"]
    return {"by_status": by_status, "by_eligibility": by_elig, "due_this_week": soon, "new_eligible": new_elig,
            "total": sum(by_status.values()), "contacts": db.query("SELECT COUNT(*) n FROM contacts")[0]["n"],
            "llm_available": llm.available(), "last_run": sources.STATE["last_run"], "running": sources.STATE["running"],
            "demo": demo.DEMO, "repo": demo.REPO_URL}


# ---------------- autofill (browser extension) ----------------
@app.get("/api/autofill/profile")
def autofill_profile():
    prof = config.load("profile")
    p, a = prof["personal"], prof["answers"]
    edu = (prof.get("education") or [{}])[0]
    phone = p.get("phone", "")
    cc = p.get("phone_country_code", "")
    national = re.sub(r"^\s*" + re.escape(cc), "", phone).strip() if cc else phone
    flat = {
        **{k: v for k, v in p.items() if isinstance(v, str)},
        "full_name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
        "phone_national": re.sub(r"[^\d]", "", national), "website": p.get("portfolio") or p.get("github"),
        "school": edu.get("school", ""), "degree": edu.get("degree", ""), "major": edu.get("major", ""),
        "gpa": edu.get("gpa", ""), "edu_start_year": edu.get("start_year", ""),
        "grad_year": str(prof.get("graduation_year") or edu.get("end_year") or ""),
        "current_company": prof.get("current_company", ""), "current_title": prof.get("current_title", ""),
        "total_experience_years": str(prof.get("total_experience_years") or 0),
        "skills": ", ".join(prof.get("skills", [])), "summary": prof.get("summary", ""),
        **{k: str(v) for k, v in a.items()},
        "today": date.today().isoformat(),
    }
    return {"fields": flat, "custom_answers": [c for c in prof.get("custom_answers", []) if c.get("match") and c.get("answer")],
            "has_resume": bool(prof.get("resume_file")), "resume_name": prof.get("resume_file")}


class AnswerBody(BaseModel):
    question: str
    url: Optional[str] = None
    max_words: int = 150


@app.post("/api/autofill/answer")
def autofill_answer(body: AnswerBody):
    job = _find_by_url(body.url) if body.url else None
    return {"answer": llm.answer_question(config.load("profile"), job, body.question, body.max_words)}


# ---------------- UI + scheduler ----------------
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


def _scheduler():
    time.sleep(5)
    while True:
        s = config.load("settings")
        if s.get("auto_refresh"):
            last = db.query("SELECT MAX(started_at) t FROM runs")[0]["t"]
            due = not last or (time.time() - _ts(last)) > float(s.get("refresh_hours", 6)) * 3600
            if due and not sources.STATE["running"]:
                sources.refresh_all()
        time.sleep(300)


def _email_scheduler():
    time.sleep(10)
    last = 0.0
    while True:
        s = config.load("settings")
        if s.get("email_enabled") and time.time() - last > float(s.get("email_poll_minutes") or 5) * 60:
            last = time.time()
            try:
                email_alerts.poll(sources._log)
            except Exception as e:
                email_alerts.STATE["error"] = f"{type(e).__name__}: {e}"
                sources._log(f"email poll failed: {e}")
        time.sleep(30)


def _ts(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso).timestamp()

