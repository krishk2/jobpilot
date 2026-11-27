"""Import jobs from job-alert emails (LinkedIn, Naukri, Indeed, Glassdoor, Workday alerts, …).

Setup: a Gmail filter puts alert emails under one label (default "JobPilot"); JobPilot reads that
label over IMAP (read-only, with a Gmail App Password) every few minutes, extracts job links and adds
them to the pool. Nothing is forwarded anywhere and nothing is modified in the mailbox.
"""
from __future__ import annotations

import email
import imaplib
import re
import time
from datetime import date, timedelta
from email.header import decode_header, make_header
from email.message import Message
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

from .. import config, db
from ..util import job_id, now_iso
from .url_import import fetch_url

db.execute("CREATE TABLE IF NOT EXISTS emails (message_id TEXT PRIMARY KEY, subject TEXT, sender TEXT, processed_at TEXT, jobs_found INTEGER, jobs_new INTEGER)")

# canonical-URL builders for job links found in alert emails
PATTERNS: list[tuple[str, re.Pattern, callable]] = [
    ("linkedin", re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*-)?(\d{6,})"), lambda m, u: f"https://www.linkedin.com/jobs/view/{m.group(1)}/"),
    ("indeed", re.compile(r"indeed\.[a-z.]+/.*[?&](?:jk|vjk)=([0-9a-f]{16})"), lambda m, u: f"https://{urlparse(u).netloc}/viewjob?jk={m.group(1)}"),
    ("naukri", re.compile(r"naukri\.com/job-listings-[^?#\s]+"), lambda m, u: "https://www." + m.group(0)),
    ("glassdoor", re.compile(r"glassdoor\.[a-z.]+/(?:job-listing|partner/jobListing)[^\s#]*"), lambda m, u: u.split("#")[0]),
    ("workday", re.compile(r"[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[^/]+/job/[^?#\s]+"), lambda m, u: "https://" + m.group(0)),
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/[^/]+/jobs/\d+"), lambda m, u: "https://" + m.group(0)),
    ("lever", re.compile(r"jobs\.lever\.co/[^/]+/[0-9a-f-]{36}"), lambda m, u: "https://" + m.group(0)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/[^/]+/[0-9a-f-]{36}"), lambda m, u: "https://" + m.group(0)),
    ("instahyre", re.compile(r"instahyre\.com/job-\d+[^?#\s]*"), lambda m, u: "https://www." + m.group(0)),
    ("wellfound", re.compile(r"wellfound\.com/jobs/\d+[^?#\s]*"), lambda m, u: "https://" + m.group(0)),
]
# Hosts we don't fetch per job (they rate-limit / block automated page loads). Email details are used instead.
NO_FETCH = {"linkedin", "glassdoor", "indeed"}
GENERIC_ANCHOR = re.compile(r"^(view|apply|see|easy apply|view job|apply now|see job|learn more|\d+ (applicants?|connections?)|new|actively recruiting|promoted)\b", re.I)
STATE = {"last_poll": None, "last_result": None, "error": None}


def _unwrap(url: str) -> str:
    """Follow common redirect wrappers (?url=, ?q=, ?u=) found in email links."""
    for _ in range(3):
        qs = parse_qs(urlparse(url).query)
        inner = next((v[0] for k in ("url", "q", "u", "redirect", "dest", "target") for v in [qs.get(k)] if v and v[0].startswith("http")), None)
        if not inner:
            break
        url = unquote(inner)
    return url


def _canon(url: str) -> tuple[str, str] | None:
    url = _unwrap(url)
    for source, rx, build in PATTERNS:
        m = rx.search(url)
        if m:
            return source, build(m, url)
    return None


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node else ""


def _context(a) -> list[str]:
    """Text lines near a job link: typically 'Company · Location' under the title in alert emails."""
    box = a
    for _ in range(4):
        if box.parent is None:
            break
        box = box.parent
        if box.name in ("td", "table", "tr", "li") and len(_text(box)) > len(_text(a)) + 3:
            break
    lines = [l.strip() for l in box.get_text("\n", strip=True).split("\n") if l.strip()]
    return lines[:8]


def parse_message(msg: Message) -> list[dict]:
    """Extract job candidates from one alert email."""
    html, plain = None, None
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype in ("text/html", "text/plain") and not part.get_filename():
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html" and html is None:
                html = text
            elif ctype == "text/plain" and plain is None:
                plain = text
    jobs: dict[str, dict] = {}
    if html:
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            c = _canon(a["href"])
            if not c:
                continue
            source, url = c
            j = jobs.setdefault(url, {"url": url, "source": source, "title": "", "company": "", "location": ""})
            anchor = _text(a)
            if anchor and not GENERIC_ANCHOR.match(anchor) and len(anchor) > len(j["title"]) and len(anchor) < 140:
                j["title"] = anchor
                ctx = [l for l in _context(a) if l != anchor and not GENERIC_ANCHOR.match(l)]
                # "Company · Location" (LinkedIn), or company / location on separate lines
                dot = next((l for l in ctx if "·" in l), None)
                if dot:
                    parts = [p.strip() for p in dot.split("·") if p.strip()]
                    j["company"], j["location"] = parts[0], (parts[1] if len(parts) > 1 else "")
                elif ctx:
                    j["company"] = ctx[0][:80]
                    if len(ctx) > 1 and len(ctx[1]) < 80:
                        j["location"] = ctx[1]
    elif plain:
        for u in re.findall(r"https?://[^\s<>\"')]+", plain):
            c = _canon(u)
            if c:
                jobs.setdefault(c[1], {"url": c[1], "source": c[0], "title": "", "company": "", "location": ""})
    return list(jobs.values())


def _decode(h: str | None) -> str:
    try:
        return str(make_header(decode_header(h or "")))
    except Exception:
        return h or ""


def import_candidates(cands: list[dict], log=print) -> tuple[int, int]:
    from . import enrich  # late import: avoid cycle
    from .url_import import build_manual_job

    profile, settings = config.load("profile"), config.load("settings")
    new = 0
    for c in cands:
        if db.query("SELECT 1 FROM jobs WHERE url = ? OR apply_url = ? LIMIT 1", (c["url"], c["url"])):
            continue
        data = {}
        if c["source"] not in NO_FETCH:
            try:
                data = fetch_url(c["url"])
                time.sleep(1.5)  # gentle with job sites
            except Exception as e:
                log(f"email: couldn't fetch {c['url'][:70]}: {type(e).__name__}")
        fields = {**{k: v for k, v in data.items() if v and k != "deadline"},
                  **{k: c[k] for k in ("title", "company", "location") if c.get(k) and not data.get(k)}}
        job = build_manual_job(c["url"], fields, fetch=False)
        job.pop("_fetch_error", None)
        job.update(source=c["source"], status="new", manual=0, id=job_id("email", c["url"]))
        if not job.get("company"):
            host = urlparse(c["url"]).netloc
            job["company"] = host.split(".")[0] if c["source"] in ("workday",) else ""
        if data.get("deadline"):
            job["deadline"], job["deadline_source"] = data["deadline"], "source"
        if not job.get("description"):
            job["description"] = ""
        enrich(job, profile, settings)
        from . import skip_if_ineligible
        if skip_if_ineligible(job, settings):
            continue
        if db.upsert_job(job):
            new += 1
    return len(cands), new


def poll(log=print) -> dict:
    s = config.load("settings")
    if not (s.get("email_user") and s.get("email_app_password")):
        raise RuntimeError("Email not configured: add your address and an App Password in Sources & settings.")
    since = (date.today() - timedelta(days=int(s.get("email_lookback_days") or 7))).strftime("%d-%b-%Y")
    found = new = mails = 0
    M = imaplib.IMAP4_SSL(s.get("email_imap_host") or "imap.gmail.com")
    try:
        M.login(s["email_user"], s["email_app_password"].replace(" ", ""))
        label = s.get("email_label") or "JobPilot"
        typ, _ = M.select(f'"{label}"', readonly=True)  # readonly: never marks mails as read
        if typ != "OK":
            raise RuntimeError(f"Label/folder '{label}' not found in the mailbox. Create the Gmail filter + label first.")
        typ, data = M.search(None, "SINCE", since)
        for num in (data[0].split() if data and data[0] else []):
            typ, hdr = M.fetch(num, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
            mid = (email.message_from_bytes(hdr[0][1]).get("Message-ID") or f"num-{num.decode()}").strip()
            if db.query("SELECT 1 FROM emails WHERE message_id=?", (mid,)):
                continue
            typ, raw = M.fetch(num, "(BODY.PEEK[])")
            msg = email.message_from_bytes(raw[0][1])
            cands = parse_message(msg)
            f, n = import_candidates(cands, log)
            found, new, mails = found + f, new + n, mails + 1
            db.execute("INSERT OR REPLACE INTO emails VALUES (?,?,?,?,?,?)", (mid, _decode(msg.get("Subject"))[:200], _decode(msg.get("From"))[:200], now_iso(), f, n))
            log(f"email: '{_decode(msg.get('Subject'))[:60]}': {f} jobs, {n} new")
    finally:
        try:
            M.logout()
        except Exception:
            pass
    res = {"emails": mails, "jobs_found": found, "jobs_new": new, "at": now_iso()}
    STATE.update(last_poll=res["at"], last_result=res, error=None)
    return res


def test_connection() -> dict:
    s = config.load("settings")
    M = imaplib.IMAP4_SSL(s.get("email_imap_host") or "imap.gmail.com")
    try:
        M.login(s["email_user"], s["email_app_password"].replace(" ", ""))
        label = s.get("email_label") or "JobPilot"
        typ, data = M.select(f'"{label}"', readonly=True)
        if typ != "OK":
            return {"ok": False, "detail": f"Logged in, but label '{label}' doesn't exist yet. Create the Gmail filter + label."}
        return {"ok": True, "detail": f"Connected. Label '{label}' has {int(data[0])} emails."}
    except imaplib.IMAP4.error as e:
        return {"ok": False, "detail": f"Login failed ({e}). Use a Gmail App Password, not your normal password."}
    finally:
        try:
            M.logout()
        except Exception:
            pass
