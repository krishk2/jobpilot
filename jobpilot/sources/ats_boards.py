"""Public job-board APIs: Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka.

All of these are the same JSON feeds the companies' own career pages use; none need auth.
Each fetcher yields normalized job dicts.
"""
from __future__ import annotations

import html
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterator
from urllib.parse import urlparse

import httpx

from ..util import UA, html_to_text, job_id, to_date_str

TitleFilter = Callable[[str], bool]
_client = httpx.Client(timeout=30, headers={"User-Agent": UA, "Accept": "application/json"}, follow_redirects=True)


def _req(method: str, url: str, tries: int = 4, **kw) -> httpx.Response:
    """HTTP with backoff on 429/5xx (Workday in particular rate-limits bursts)."""
    delay = 3.0
    for i in range(tries):
        r = _client.request(method, url, **kw)
        if r.status_code not in (429, 500, 502, 503, 504) or i == tries - 1:
            return r
        time.sleep(float(r.headers.get("retry-after") or delay))
        delay *= 2
    return r


def _job(**kw) -> dict:
    kw.setdefault("deadline_source", "source" if kw.get("deadline") else None)
    return kw


def greenhouse(token: str, title_ok: TitleFilter) -> Iterator[dict]:
    r = _client.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", params={"content": "true"})
    r.raise_for_status()
    for j in r.json().get("jobs", []):
        if not title_ok(j.get("title", "")):
            continue
        loc = (j.get("location") or {}).get("name", "")
        yield _job(
            id=job_id("greenhouse", token, str(j["id"])), source="greenhouse",
            company=j.get("company_name") or token, title=j["title"], location=loc,
            url=j.get("absolute_url"), apply_url=j.get("absolute_url"),
            description=html_to_text(html.unescape(j.get("content", ""))),
            posted_at=to_date_str(j.get("first_published") or j.get("updated_at")),
            remote=int("remote" in loc.lower()),
        )


def lever(company: str, title_ok: TitleFilter) -> Iterator[dict]:
    r = _client.get(f"https://api.lever.co/v0/postings/{company}", params={"mode": "json"})
    if r.status_code == 404:  # EU-hosted boards
        r = _client.get(f"https://api.eu.lever.co/v0/postings/{company}", params={"mode": "json"})
    r.raise_for_status()
    for j in r.json():
        if not title_ok(j.get("text", "")):
            continue
        cats = j.get("categories") or {}
        parts = [j.get("descriptionPlain", "")]
        for lst in j.get("lists", []):
            parts.append(f"\n{lst.get('text', '')}\n{html_to_text(lst.get('content', ''))}")
        parts.append(j.get("additionalPlain", ""))
        sal = j.get("salaryRange") or {}
        yield _job(
            id=job_id("lever", company, j["id"]), source="lever", company=company, title=j["text"],
            location=cats.get("location", ""), url=j.get("hostedUrl"), apply_url=j.get("applyUrl"),
            description="\n".join(p for p in parts if p), posted_at=to_date_str(j.get("createdAt")),
            employment_type=cats.get("commitment"), remote=int(j.get("workplaceType") == "remote"),
            salary=f"{sal.get('currency', '')} {sal.get('min', '')}-{sal.get('max', '')} {sal.get('interval', '')}".strip() if sal else None,
        )


def ashby(org: str, title_ok: TitleFilter) -> Iterator[dict]:
    r = _client.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}", params={"includeCompensation": "true"})
    r.raise_for_status()
    for j in r.json().get("jobs", []):
        if not title_ok(j.get("title", "")) or j.get("isListed") is False:
            continue
        comp = (j.get("compensation") or {}).get("compensationTierSummary")
        yield _job(
            id=job_id("ashby", org, j["id"]), source="ashby", company=org, title=j["title"].strip(),
            location=j.get("location", ""), url=j.get("jobUrl"), apply_url=j.get("applyUrl"),
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
            posted_at=to_date_str(j.get("publishedAt")), employment_type=j.get("employmentType"),
            remote=int(bool(j.get("isRemote"))), salary=comp,
        )


def smartrecruiters(company: str, title_ok: TitleFilter) -> Iterator[dict]:
    base = f"https://api.smartrecruiters.com/v1/companies/{company}/postings"
    r = _client.get(base, params={"limit": 100})
    r.raise_for_status()
    wanted = [p for p in r.json().get("content", []) if title_ok(p.get("name", ""))]

    def detail(p: dict) -> dict:
        d = _client.get(f"{base}/{p['id']}").json()
        secs = ((d.get("jobAd") or {}).get("sections") or {})
        desc = "\n\n".join(html_to_text((secs.get(k) or {}).get("text", "")) for k in ("jobDescription", "qualifications", "additionalInformation"))
        loc = p.get("location") or {}
        return _job(
            id=job_id("smartrecruiters", company, p["id"]), source="smartrecruiters",
            company=(p.get("company") or {}).get("name", company), title=p["name"],
            location=", ".join(x for x in (loc.get("city"), loc.get("country")) if x),
            url=f"https://jobs.smartrecruiters.com/{company}/{p['id']}", apply_url=d.get("applyUrl"),
            description=desc, posted_at=to_date_str(p.get("releasedDate")),
            employment_type=(p.get("typeOfEmployment") or {}).get("label"), remote=int(bool(loc.get("remote"))),
        )

    with ThreadPoolExecutor(6) as ex:
        yield from ex.map(detail, wanted)


def _workday_parts(url: str) -> tuple[str, str, str]:
    """https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite -> (host, tenant, site)."""
    u = urlparse(url if "://" in url else "https://" + url)
    segs = [s for s in u.path.split("/") if s and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", s)]
    if not segs:
        raise ValueError(f"Workday URL needs the career-site path, e.g. https://x.wd5.myworkdayjobs.com/SiteName (got {url})")
    return u.netloc, u.netloc.split(".")[0], segs[0]


def workday(site_url: str, title_ok: TitleFilter, search_text: str = "", max_jobs: int = 200) -> Iterator[dict]:
    host, tenant, site = _workday_parts(site_url)
    api = f"https://{host}/wday/cxs/{tenant}/{site}"
    postings, offset = [], 0
    while offset < max_jobs:
        r = _req("POST", f"{api}/jobs", json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": search_text})
        r.raise_for_status()
        batch = r.json().get("jobPostings", [])
        postings += [p for p in batch if title_ok(p.get("title", ""))]
        if len(batch) < 20:
            break
        offset += 20
        time.sleep(1)

    def detail(p: dict) -> dict:
        info = _req("GET", f"{api}{p['externalPath']}").json().get("jobPostingInfo", {})
        deadline = to_date_str(info.get("endDate"))
        return _job(
            id=job_id("workday", host, p["externalPath"]), source="workday",
            company=tenant, title=p["title"], location=info.get("location") or p.get("locationsText", ""),
            url=info.get("externalUrl") or f"https://{host}/{site}{p['externalPath']}",
            apply_url=(info.get("externalUrl") or f"https://{host}/{site}{p['externalPath']}") + "/apply",
            description=html_to_text(info.get("jobDescription")),
            posted_at=to_date_str(info.get("startDate") or p.get("postedOn")),
            deadline=deadline, employment_type=info.get("timeType"),
            remote=int("remote" in (info.get("location") or "").lower()),
        )

    with ThreadPoolExecutor(2) as ex:
        for res in ex.map(lambda p: _safe(detail, p), postings):
            if res:
                yield res


def keka(tenant: str, title_ok: TitleFilter) -> Iterator[dict]:
    """Keka careers: the portal UUID is embedded in the careers page; jobs come from the embed feed."""
    tenant = tenant.replace("https://", "").split(".keka.com")[0]
    page = _client.get(f"https://{tenant}.keka.com/careers/").text
    m = re.search(r"/ats/documents/([0-9a-fA-F-]{36})", page)
    if not m:
        raise ValueError(f"Could not find Keka portal id for '{tenant}' (is it a valid <tenant>.keka.com?)")
    r = _client.get(f"https://{tenant}.keka.com/careers/api/embedjobs/default/active/{m.group(1)}")
    r.raise_for_status()
    for j in r.json():
        if not title_ok(j.get("title", "")):
            continue
        locs = j.get("jobLocations") or []
        loc = "; ".join(
            ", ".join(str(v) for k, v in l.items() if v and isinstance(v, str) and k.lower() in ("city", "state", "countryname", "country", "name"))
            if isinstance(l, dict) else str(l) for l in locs
        )
        sal = j.get("salaryRange") or {}
        exp = j.get("experience")
        desc = html_to_text(j.get("description"))
        if exp not in (None, "", "0"):
            desc = f"Experience: {exp} years\n\n{desc}"
        yield _job(
            id=job_id("keka", tenant, str(j["id"])), source="keka", company=tenant, title=j["title"], location=loc,
            url=f"https://{tenant}.keka.com/careers/jobdetails/{j['id']}", apply_url=f"https://{tenant}.keka.com/careers/jobdetails/{j['id']}",
            description=desc, posted_at=to_date_str(j.get("publishedOn")),
            employment_type={"1": "Part-time", "2": "Full-time"}.get(str(j.get("jobType")), None),
            salary=j.get("salaryRangeFormat") or (f"{sal.get('currency', '')} {sal.get('min', '')}-{sal.get('max', '')}" if sal.get("min") else None),
        )


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None
