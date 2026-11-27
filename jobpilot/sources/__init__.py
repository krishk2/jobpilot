"""Refresh pipeline: fetch every configured source → filter titles → score → store."""
from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from typing import Callable

from .. import ats, config, db, eligibility
from ..util import now_iso
from . import aggregators, ats_boards
from .url_import import extract_deadline

STATE = {"running": False, "log": [], "last_run": None, "last_new": 0, "last_skipped": 0}
_run_lock = threading.Lock()
# Jobs dropped at fetch time because they're clearly not eligible (cleared whenever the profile changes).
db.execute("CREATE TABLE IF NOT EXISTS skipped (id TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT, reason TEXT, at TEXT)")


def skip_if_ineligible(job: dict, settings: dict) -> bool:
    """True (and remembered) when the job should not be stored: clearly ineligible and the user wants a clean pool."""
    if not settings.get("skip_ineligible_on_fetch", True) or job.get("eligibility_status") != "ineligible" or job.get("manual"):
        return False
    reason = "; ".join(r for r in (job.get("eligibility") or {}).get("reasons", []) if not r.startswith(("Experience OK", "Batch "))) or "not eligible"
    db.execute("INSERT OR REPLACE INTO skipped VALUES (?,?,?,?,?,?)", (job["id"], job.get("title"), job.get("company"), job.get("url"), reason[:300], now_iso()))
    return True


def is_skipped(jid: str) -> bool:
    return bool(db.query("SELECT 1 FROM skipped WHERE id=?", (jid,)))


def _log(msg: str) -> None:
    STATE["log"] = (STATE["log"] + [f"{now_iso()[11:19]} {msg}"])[-200:]


def make_title_filter(sources: dict, profile: dict) -> Callable[[str], bool]:
    must = [k.lower() for k in sources.get("title_must_match_any", []) if k]
    excl = [k.lower() for k in profile.get("preferences", {}).get("exclude_title_keywords", []) if k]

    def ok(title: str) -> bool:
        t = (title or "").lower()
        if must and not any(re.search(rf"(?<![a-z]){re.escape(k)}", t) for k in must):
            return False
        return not any(re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t) for k in excl)
    return ok


def enrich(job: dict, profile: dict, settings: dict) -> dict:
    """Deadline (stated / extracted / estimated), eligibility and ATS score."""
    if not job.get("deadline"):
        d = extract_deadline(job.get("description", ""))
        if d:
            job["deadline"], job["deadline_source"] = d, "extracted"
        else:
            # No stated deadline: assume ~N days after posting, but the job is live right now, so never in the past.
            base = date.fromisoformat(job["posted_at"]) if job.get("posted_at") else date.today()
            est = max(base + timedelta(days=int(settings.get("estimate_deadline_days", 30))), date.today() + timedelta(days=7))
            job["deadline"] = est.isoformat()
            job["deadline_source"] = "estimated"
    el = eligibility.check(profile, job)
    job["eligibility"], job["eligibility_status"] = el, el["status"]
    sc = ats.score(profile, job)
    job["ats"], job["ats_score"] = sc, sc["score"]
    return job


def _tasks(sources: dict, title_ok, profile: dict):
    for t in sources.get("greenhouse", []):
        yield f"greenhouse:{t}", lambda t=t: ats_boards.greenhouse(t, title_ok)
    for t in sources.get("lever", []):
        yield f"lever:{t}", lambda t=t: ats_boards.lever(t, title_ok)
    for t in sources.get("ashby", []):
        yield f"ashby:{t}", lambda t=t: ats_boards.ashby(t, title_ok)
    for t in sources.get("smartrecruiters", []):
        yield f"smartrecruiters:{t}", lambda t=t: ats_boards.smartrecruiters(t, title_ok)
    for t in sources.get("workday", []):
        yield f"workday:{t.split('//')[-1].split('.')[0]}", lambda t=t: ats_boards.workday(t, title_ok, sources.get("workday_search_text", ""))
    for t in sources.get("keka", []):
        yield f"keka:{t}", lambda t=t: ats_boards.keka(t, title_ok)
    search = sources.get("search", {})
    if search.get("enabled") and search.get("terms"):
        yield "search:" + ",".join(search.get("sites", [])), lambda: aggregators.jobspy_search(search, title_ok, _log)


def _run_one(name: str, fn, profile: dict, settings: dict) -> tuple[int, int]:
    started, found, new, skipped = now_iso(), 0, 0, 0
    err = None
    try:
        for job in fn():
            found += 1
            if db.get_job(job["id"]) is None:
                if is_skipped(job["id"]):
                    skipped += 1
                    continue
                enrich(job, profile, settings)
                if skip_if_ineligible(job, settings):
                    skipped += 1
                    continue
            if db.upsert_job(job):
                new += 1
    except Exception as e:
        err = f"{type(e).__name__}: {str(e)[:200]}"
        _log(f"{name} failed: {err}")
    db.execute("INSERT INTO runs (started_at, finished_at, source, found, new, error) VALUES (?,?,?,?,?,?)", (started, now_iso(), name, found, new, err))
    _log(f"{name}: {found} matching, {new} new" + (f", {skipped} skipped (not eligible)" if skipped else ""))
    STATE["last_skipped"] += skipped
    return found, new


def refresh_all(only: str | list[str] | None = None) -> int:
    if not _run_lock.acquire(blocking=False):
        return 0
    STATE["running"], STATE["log"], STATE["last_skipped"] = True, [], 0
    total_new = 0
    try:
        sources, profile, settings = config.load("sources"), config.load("profile"), config.load("settings")
        title_ok = make_title_filter(sources, profile)
        wanted = [only] if isinstance(only, str) else (only or [])
        tasks = [(n, f) for n, f in _tasks(sources, title_ok, profile) if not wanted or any(n.startswith(o) for o in wanted)]
        _log(f"Refreshing {len(tasks)} sources…")
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(_run_one, n, f, profile, settings) for n, f in tasks]
            for fut in as_completed(futs):
                total_new += fut.result()[1]
        _log(f"Done. {total_new} new jobs, {STATE['last_skipped']} skipped as not eligible.")
        if settings.get("ai_screen_on_fetch"):
            ai_screen(int(settings.get("ai_screen_max_per_run") or 20))
    finally:
        STATE.update(running=False, last_run=now_iso(), last_new=total_new)
        _run_lock.release()
    return total_new


def ai_screen(limit: int) -> int:
    """Have the AI read JDs the rules couldn't decide ('maybe') and settle eligibility. Newest first."""
    from .. import llm
    if not llm.available("screen"):
        _log("AI screening skipped: no Claude/Groq key configured")
        return 0
    profile, settings = config.load("profile"), config.load("settings")
    rows = db.query("SELECT * FROM jobs WHERE eligibility_status='maybe' AND analysis IS NULL AND status='new' "
                    "AND length(description) > 300 ORDER BY first_seen DESC LIMIT ?", (limit,))
    done = 0
    gap = 8 if llm.provider_for("screen") == "groq" else 0  # stay under Groq free-tier tokens/minute
    for j in rows:
        try:
            a = llm.analyze_jd(j, task="screen")
        except Exception as e:
            _log(f"AI screening stopped: {e}")
            break
        upd = {"analysis": a}
        if a.get("application_deadline") and j.get("deadline_source") in (None, "estimated"):
            upd.update(deadline=a["application_deadline"], deadline_source="extracted")
        db.update_job(j["id"], **upd)
        j.update(upd)
        el = eligibility.check(profile, j)
        db.update_job(j["id"], eligibility=el, eligibility_status=el["status"])
        if el["status"] == "ineligible" and settings.get("skip_ineligible_on_fetch", True):
            skip_if_ineligible({**j, "eligibility": el, "eligibility_status": "ineligible"}, settings)
            db.execute("DELETE FROM jobs WHERE id=? AND status='new'", (j["id"],))
        done += 1
        _log(f"AI screened: {j['title'][:50]} @ {j['company']} → {el['status']}")
        time.sleep(gap)
    return done


def rescore_all() -> int:
    """Re-run eligibility + ATS for every stored job (after profile edits)."""
    profile = config.load("profile")
    db.execute("DELETE FROM skipped")  # profile changed: previously skipped jobs get re-evaluated next fetch
    n = 0
    for j in db.query("SELECT * FROM jobs"):
        el = eligibility.check(profile, j)
        sc = ats.score(profile, j)
        db.update_job(j["id"], eligibility=el, eligibility_status=el["status"], ats=sc, ats_score=sc["score"])
        n += 1
    return n
