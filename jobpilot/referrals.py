"""Referral leads: your LinkedIn connections (CSV export) matched to companies in the job pool,
plus ready-made LinkedIn searches for referrers / hiring posts, plus a manual contacts tracker."""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from urllib.parse import quote_plus

from . import db
from .util import norm_company, now_iso


def import_linkedin_csv(raw: bytes) -> int:
    """LinkedIn → Settings → Data privacy → Get a copy of your data → Connections. Has a few note lines first."""
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("First Name")), 0)
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    existing = {(r["name"], r["company"]) for r in db.query("SELECT name, company FROM contacts")}
    n = 0
    for row in reader:
        name = f"{row.get('First Name', '')} {row.get('Last Name', '')}".strip()
        company = (row.get("Company") or "").strip()
        if not name or (name, company) in existing:
            continue
        db.execute(
            "INSERT INTO contacts (name, company, position, url, email, source, connected_on, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (name, company, row.get("Position", ""), row.get("URL", ""), row.get("Email Address", ""), "linkedin", row.get("Connected On", ""), now_iso()),
        )
        n += 1
    return n


def _match(company: str, contacts: list[dict]) -> list[dict]:
    key = norm_company(company)
    if len(key) < 2:
        return []
    return [c for c in contacts if (ck := norm_company(c["company"])) and (ck == key or (len(key) >= 4 and (key in ck or ck in key)))]


def for_company(company: str) -> dict:
    contacts = db.query("SELECT * FROM contacts")
    return {"contacts": _match(company, contacts), "links": search_links(company)}


def search_links(company: str) -> list[dict[str, str]]:
    q = quote_plus
    return [
        {"label": "1st/2nd-degree connections at company", "url": f"https://www.linkedin.com/search/results/people/?keywords={q(company)}&network=%5B%22F%22%2C%22S%22%5D"},
        {"label": "Recruiters / talent acquisition", "url": f"https://www.linkedin.com/search/results/people/?keywords={q(company + ' recruiter OR talent acquisition')}"},
        {"label": "Recent 'hiring' posts", "url": f"https://www.linkedin.com/search/results/content/?keywords={q(company + ' hiring')}&sortBy=%22date_posted%22"},
        {"label": "Recent 'referral' posts", "url": f"https://www.linkedin.com/search/results/content/?keywords={q(company + ' referral')}&sortBy=%22date_posted%22"},
        {"label": "Reddit referral threads", "url": f"https://www.reddit.com/search/?q={q(company + ' referral')}&sort=new"},
    ]


def leads() -> list[dict]:
    """Companies with open (not applied/rejected) eligible-ish jobs, ranked by how many contacts you have there."""
    jobs = db.query(
        "SELECT id, company, title, deadline, eligibility_status, status FROM jobs "
        "WHERE status IN ('new','saved') AND COALESCE(eligibility_status,'maybe') != 'ineligible'"
    )
    contacts = db.query("SELECT * FROM contacts")
    by_co: dict[str, dict] = defaultdict(lambda: {"jobs": [], "contacts": []})
    for j in jobs:
        if not j["company"]:
            continue
        k = norm_company(j["company"])
        by_co[k]["company"] = j["company"]
        by_co[k]["jobs"].append(j)
    out = []
    for k, v in by_co.items():
        v["contacts"] = _match(v["company"], contacts)
        v["links"] = search_links(v["company"])
        out.append(v)
    return sorted(out, key=lambda v: (-len(v["contacts"]), -len(v["jobs"])))
