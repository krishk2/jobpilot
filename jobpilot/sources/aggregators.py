"""LinkedIn / Indeed / Naukri / Glassdoor / Google Jobs via the open-source python-jobspy scraper."""
from __future__ import annotations

import math
from typing import Callable, Iterator

from ..util import job_id, to_date_str


def _clean(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v


def jobspy_search(cfg: dict, title_ok: Callable[[str], bool], log: Callable[[str], None]) -> Iterator[dict]:
    try:
        from jobspy import scrape_jobs
    except ImportError:
        log("python-jobspy not installed: pip install python-jobspy (skipping LinkedIn/Indeed/Naukri search)")
        return
    sites = cfg.get("sites") or ["linkedin", "indeed"]
    for term in cfg.get("terms", []):
        for loc in cfg.get("locations", [""]):
            for site in sites:  # one site at a time so a block on one doesn't kill the rest
                try:
                    df = scrape_jobs(
                        site_name=[site], search_term=term, location=loc,
                        google_search_term=f"{term} jobs in {loc} since last week",
                        results_wanted=int(cfg.get("results_per_site", 25)),
                        hours_old=int(cfg.get("hours_old", 72)),
                        country_indeed=cfg.get("country_indeed", "India"),
                        linkedin_fetch_description=True, description_format="markdown", verbose=0,
                    )
                except Exception as e:  # scrapers break / get rate-limited; keep going
                    log(f"{site} '{term}' @ {loc}: {type(e).__name__}: {str(e)[:150]}")
                    continue
                for row in df.to_dict("records"):
                    title = _clean(row.get("title")) or ""
                    if not title_ok(title):
                        continue
                    lo, hi = _clean(row.get("min_amount")), _clean(row.get("max_amount"))
                    salary = None
                    if lo or hi:
                        salary = f"{_clean(row.get('currency')) or ''} {lo or ''}-{hi or ''} {_clean(row.get('interval')) or ''}".strip()
                    url = _clean(row.get("job_url"))
                    yield {
                        "id": job_id(str(_clean(row.get("company")) or ""), title, str(_clean(row.get("location")) or "")),
                        "source": str(_clean(row.get("site")) or site), "company": _clean(row.get("company")) or "",
                        "title": title, "location": _clean(row.get("location")) or "", "url": url,
                        "apply_url": _clean(row.get("job_url_direct")) or url,
                        "description": _clean(row.get("description")) or "",
                        "posted_at": to_date_str(_clean(row.get("date_posted"))),
                        "employment_type": _clean(row.get("job_type")), "remote": int(bool(_clean(row.get("is_remote")))),
                        "salary": salary,
                    }
