"""Paste any links → JobPilot figures out what each one is.

* A single job posting (any site)          → added to the pool
* A company careers board (Greenhouse/Lever/Ashby/SmartRecruiters/Workday/Keka) → added to Sources and fetched
* A company's own careers page              → we look inside it for an embedded board of the above kinds
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

import httpx

from .. import config
from ..util import UA

EMBED_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("workday", re.compile(r"(https?://[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[A-Za-z0-9_-]+)")),
    ("keka", re.compile(r"([a-z0-9-]+)\.keka\.com/careers")),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
]
NOT_SLUGS = {"embed", "js", "jobs", "v1", "api", "static", "assets", "careers", "job_board", "www", "search"}


def classify(url: str) -> dict:
    """{'kind': 'board', 'platform', 'value'} | {'kind': 'job'} | {'kind': 'page'} (unknown; inspect HTML)."""
    u = urlparse(url if "://" in url else "https://" + url)
    host, segs = u.netloc.lower(), [s for s in u.path.split("/") if s]
    q = parse_qs(u.query)
    if "greenhouse.io" in host:
        if "for" in q:
            return {"kind": "board", "platform": "greenhouse", "value": q["for"][0]}
        if len(segs) >= 3 and segs[1] == "jobs" or "gh_jid" in q:
            return {"kind": "job"}
        if segs and segs[0] not in NOT_SLUGS:
            return {"kind": "board", "platform": "greenhouse", "value": segs[0]}
    if "gh_jid" in q:
        return {"kind": "job"}
    if "lever.co" in host and segs:
        return {"kind": "job"} if len(segs) >= 2 else {"kind": "board", "platform": "lever", "value": segs[0]}
    if "ashbyhq.com" in host and segs:
        return {"kind": "job"} if len(segs) >= 2 else {"kind": "board", "platform": "ashby", "value": segs[0]}
    if "smartrecruiters.com" in host and segs:
        return {"kind": "job"} if len(segs) >= 2 else {"kind": "board", "platform": "smartrecruiters", "value": segs[0]}
    if "myworkdayjobs.com" in host:
        if "job" in segs:
            return {"kind": "job"}
        site = [s for s in segs if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", s)]
        if site:
            return {"kind": "board", "platform": "workday", "value": f"https://{host}/{site[0]}"}
    if host.endswith(".keka.com"):
        if "jobdetails" in segs:
            return {"kind": "job"}
        return {"kind": "board", "platform": "keka", "value": host.split(".")[0]}
    if any(k in host for k in ("linkedin.", "naukri.", "indeed.", "glassdoor.", "wellfound.", "instahyre.", "unstop.", "internshala.", "foundit.", "cutshort.")):
        return {"kind": "job"}
    return {"kind": "page"}


def find_embedded_boards(page_html: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for platform, rx in EMBED_PATTERNS:
        for m in rx.finditer(page_html):
            v = m.group(1)
            if v.lower() in NOT_SLUGS:
                continue
            if platform == "workday":
                c = classify(v)
                if c["kind"] != "board":
                    continue
                v = c["value"]
            if (platform, v) not in out:
                out.append((platform, v))
    return out[:5]


def source_task_name(platform: str, value: str) -> str:
    """Must match the names used by sources._tasks so refresh_all(only=...) can target it."""
    return f"workday:{value.split('//')[-1].split('.')[0]}" if platform == "workday" else f"{platform}:{value}"


def add_board(platform: str, value: str) -> bool:
    s = config.load("sources")
    lst = s.setdefault(platform, [])
    if value in lst:
        return False
    lst.append(value)
    config.save("sources", s)
    return True


def fetch_page(url: str) -> tuple[str, str]:
    r = httpx.get(url, headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return str(r.url), r.text
