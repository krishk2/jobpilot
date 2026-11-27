"""Import a single job from a URL (or from page text sent by the browser extension).

Most job pages (Greenhouse, Lever, Workday, LinkedIn public view, Naukri, company sites) embed a
schema.org JobPosting JSON-LD block, which includes title/company/date and often `validThrough`
(= application deadline). We use that first, then fall back to <title>/og tags + raw text.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from ..util import UA, html_to_text, job_id, now_iso, to_date_str


def _find_jobposting(obj):
    if isinstance(obj, list):
        for o in obj:
            r = _find_jobposting(o)
            if r:
                return r
    elif isinstance(obj, dict):
        t = obj.get("@type")
        if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
            return obj
        for k in ("@graph", "mainEntity", "itemListElement"):
            if k in obj:
                r = _find_jobposting(obj[k])
                if r:
                    return r
    return None


def _loc(jp: dict) -> str:
    locs = jp.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    out = []
    for l in locs:
        a = (l or {}).get("address") or {}
        if isinstance(a, str):
            out.append(a)
        else:
            out.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry") if isinstance(a.get("addressCountry"), str) else None) if x))
    if jp.get("jobLocationType") == "TELECOMMUTE":
        out.append("Remote")
    return "; ".join(o for o in out if o)


def _salary(jp: dict) -> str | None:
    s = jp.get("baseSalary")
    if not isinstance(s, dict):
        return None
    v = s.get("value") or {}
    if isinstance(v, dict):
        return f"{s.get('currency', '')} {v.get('minValue', v.get('value', ''))}-{v.get('maxValue', '')} {v.get('unitText', '')}".strip()
    return f"{s.get('currency', '')} {v}"


def parse_html(url: str, page_html: str) -> dict:
    soup = BeautifulSoup(page_html, "html.parser")
    jp = None
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            jp = _find_jobposting(json.loads(tag.string or tag.get_text() or "null"))
        except (json.JSONDecodeError, TypeError):
            continue
        if jp:
            break
    host = urlparse(url).netloc
    if jp:
        org = jp.get("hiringOrganization") or {}
        return {
            "title": html_to_text(jp.get("title", "")), "company": org.get("name", "") if isinstance(org, dict) else str(org),
            "location": _loc(jp), "description": html_to_text(jp.get("description", "")),
            "posted_at": to_date_str(jp.get("datePosted")), "deadline": to_date_str(jp.get("validThrough")),
            "employment_type": ", ".join(jp["employmentType"]) if isinstance(jp.get("employmentType"), list) else jp.get("employmentType"),
            "salary": _salary(jp), "remote": int(jp.get("jobLocationType") == "TELECOMMUTE"),
        }
    og = lambda p: (soup.find("meta", property=p) or {}).get("content", "")  # noqa: E731
    for s in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        s.decompose()
    title = og("og:title") or (soup.title.string if soup.title else "") or ""
    return {
        "title": title.strip(), "company": og("og:site_name") or host.split(".")[-2] if host.count(".") else host,
        "location": "", "description": html_to_text(str(soup.body or soup))[:20000],
    }


def fetch_url(url: str) -> dict:
    r = httpx.get(url, headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return parse_html(str(r.url), r.text)


def build_manual_job(url: str | None, fields: dict, fetch: bool = True) -> dict:
    """Merge user-supplied fields over whatever we could scrape."""
    data: dict = {}
    # The extension sends the page it already loaded, so no need to fetch again (LinkedIn etc. 429 re-fetches).
    if fetch and url and not fields.get("description") and not fields.get("page_html"):
        try:
            data = fetch_url(url)
        except Exception as e:
            data = {"_fetch_error": f"{type(e).__name__}: {e}"}
    if fields.get("page_html") and url:
        data = {**parse_html(url, fields["page_html"]), **{k: v for k, v in data.items() if v}}
    for k, v in fields.items():
        if v not in (None, "") and k not in ("page_html",):
            data[k] = v
    if not data.get("description") and fields.get("page_text"):
        data["description"] = fields["page_text"][:20000]
    data.pop("page_text", None)
    title = (data.get("title") or "Untitled role").strip()
    company = (data.get("company") or "").strip()
    host = urlparse(url).netloc if url else ""
    source = next((s for s in ("linkedin", "naukri", "indeed", "glassdoor", "workday", "greenhouse", "lever", "ashby", "keka", "wellfound", "instahyre", "unstop") if s in host), "manual")
    jid = job_id("manual", url) if url else job_id("manual", company, title, now_iso())
    return {
        "id": jid, "source": source, "company": company, "title": title,
        "location": data.get("location", ""), "url": url, "apply_url": url,
        "description": data.get("description", ""), "posted_at": data.get("posted_at"),
        "deadline": data.get("deadline"), "deadline_source": "manual" if fields.get("deadline") else ("source" if data.get("deadline") else None),
        "salary": data.get("salary"), "employment_type": data.get("employment_type"), "remote": int(bool(data.get("remote"))),
        "manual": 1, "status": "saved", "_fetch_error": data.get("_fetch_error"),
    }


DEADLINE_RE = re.compile(
    r"(?:apply\s+(?:by|before|on or before)|last\s+date(?:\s+(?:to|of|for)\s+(?:apply|application|registration)\w*)?|deadline|closing\s+date|applications?\s+(?:close|closes|due)(?:\s+on)?|registration\s+(?:closes|ends))"
    r"\s*(?:is|:|-|–)?\s*(?:on\s+)?([0-9]{1,2}(?:st|nd|rd|th)?[\s\-/.]+(?:[A-Za-z]{3,9}|\d{1,2})[\s\-/.,]+\d{4}|[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{4}-\d{2}-\d{2})",
    re.I,
)


def extract_deadline(text: str) -> str | None:
    m = DEADLINE_RE.search(text or "")
    if not m:
        return None
    raw = re.sub(r"[\-/.]", " ", m.group(1)) if not re.match(r"\d{4}-", m.group(1)) else m.group(1)
    return to_date_str(raw) or to_date_str(m.group(1))
