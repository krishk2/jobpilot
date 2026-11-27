"""Rule-based eligibility: experience, graduation batch, degree, seniority, location.

Works offline from JD text. If Claude has analyzed the JD (job['analysis']), its structured
requirements take priority over the regex guesses.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

EXP_RANGE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-|–|to)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)", re.I)
EXP_PLUS = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+\s*(?:years?|yrs?)", re.I)
EXP_MIN = re.compile(r"(?:minimum|min\.?|at\s*least|atleast|over|more than)\s*(?:of\s*)?(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)", re.I)
EXP_PLAIN = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(?:years?|yrs?)['’]?\s*(?:of\s+)?(?:\w+[\s,/-]+){0,5}?(?:experience|exp\b)", re.I)
EXP_OF = re.compile(r"experience\s*(?:of|:|-|–|required)?\s*:?\s*(?:minimum\s*|min\.?\s*|at least\s*)?(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:(?:-|–|to)\s*(\d{1,2}))?\s*\+?\s*(?:years?|yrs?)", re.I)
FRESHER = re.compile(r"\b(fresher|freshers|new\s*grad(?:uate)?s?|entry[\s-]*level|campus\s*hire|recent\s*graduate|0\s*(?:-|–|to)\s*[12]\s*(?:years?|yrs?)|no\s+experience\s+required|university\s+grad)", re.I)
BATCH_KW = re.compile(r"(batch(?:es)?|pass(?:ed|ing)?[\s-]*outs?|graduat\w*|class\s+of|year\s+of\s+(?:passing|graduation)|\byop\b|\bgrads?\b)", re.I)
YEAR = re.compile(r"\b(20[1-3]\d)\b")
YEAR_RANGE = re.compile(r"\b(20[1-3]\d)\s*(?:-|–|to|through|until)\s*(?:[a-z]{3,9}\s+)?(20[1-3]\d)\b|between\s+(?:[a-z]{3,9}\s+)?(20[1-3]\d)\s+and\s+(?:[a-z]{3,9}\s+)?(20[1-3]\d)", re.I)
NOT_BATCH_YEAR = re.compile(r"(since|founded|established|est\.|from|in business|copyright|©)\s*(?:in\s*)?$", re.I)
STUDENTS_ONLY = re.compile(r"currently\s+(?:pursuing|enrolled)|must\s+be\s+(?:currently\s+)?enrolled|returning\s+to\s+(?:school|university|college)|(?<!completed )pursuing\s+(?:a\s+|an\s+|your\s+)?(?:bachelor|master|b\.?\s?tech|m\.?\s?tech|b\.?e\b|degree|undergraduate)|(?:pre[- ]?)?final[- ]year\s+students?", re.I)
# "SDE II", "Software Engineer 2", "Engineer III", "Level 3": levels above entry
TITLE_LEVEL = re.compile(r"\b(?:sde|swe|engineer|developer|analyst|scientist|programmer|consultant|associate)\s*[-–]?\s*(ii|iii|iv|v|2|3|4|5)\b|\blevel\s*[2-9]\b|\b(?:l[5-9]|e[5-9]|ic[3-9])\b", re.I)
DEGREES = {
    "phd": re.compile(r"\b(ph\.?\s?d|doctorate)\b", re.I),
    "masters": re.compile(r"\b(m\.?\s?tech|m\.?e\.|m\.?s\.|msc|m\.sc|master'?s?|mca|mba)\b", re.I),
    "bachelors": re.compile(r"\b(b\.?\s?tech|b\.?e\.|b\.?s\.|bsc|b\.sc|bachelor'?s?|bca|undergraduate|any\s+graduate|graduate\s+degree)\b", re.I),
}
LEVEL = {"bachelors": 1, "masters": 2, "phd": 3}


def _near_exp(text: str, end: int) -> bool:
    return bool(re.search(r"experience|exp\b|work|industry|professional|relevant", text[max(0, end - 80): end + 60], re.I))


def extract_requirements(text: str) -> dict[str, Any]:
    t = text or ""
    mins: list[float] = []
    maxs: list[float] = []
    spans: list[tuple[int, int]] = []
    for m in EXP_RANGE.finditer(t):
        a, b = float(m.group(1)), float(m.group(2))
        spans.append(m.span())
        if a < b <= 30 and _near_exp(t, m.end()):
            mins.append(a)
            maxs.append(b)
    for m in EXP_OF.finditer(t):
        a = float(m.group(1))
        b = float(m.group(2)) if m.group(2) else None
        if a <= 20 and not any(s <= m.start(1) < e for s, e in spans):
            mins.append(a)
            if b and a < b <= 30:
                maxs.append(b)
            spans.append(m.span())
    for rx in (EXP_PLUS, EXP_MIN, EXP_PLAIN):
        for m in rx.finditer(t):
            if any(s <= m.start(1) < e for s, e in spans):  # upper bound of a range, already counted
                continue
            v = float(m.group(1))
            if v <= 20 and _near_exp(t, m.end()):
                mins.append(v)
    fresher = bool(FRESHER.search(t))

    years = _grad_years(t)
    students_only = bool(STUDENTS_ONLY.search(t))
    # A role targeted at specific graduating batches is an entry-level role.
    if years and not mins:
        fresher = True

    degrees = sorted({k for k, rx in DEGREES.items() if rx.search(t)}, key=LEVEL.get)
    return {
        # Strictest stated requirement wins ("3+ yrs Python, 5+ yrs overall" -> 5)
        "min_years": max(mins) if mins else (0.0 if fresher else None),
        "max_years": max(maxs) if maxs else None,
        "fresher_friendly": fresher,
        "grad_years": sorted(years),
        "degrees": degrees,
        "students_only": students_only,
    }


def _grad_years(t: str) -> set[int]:
    """Years mentioned as eligible batches: 'intended for 2026 and 2025 graduates only', 'batch 2024/2025',
    'class of 2027', 'graduating between Dec 2025 and Jun 2026', 'YOP: 2025'. Ignores 'since 2010' etc."""
    this_year = date.today().year
    out: set[int] = set()
    for m in BATCH_KW.finditer(t):
        a, b = max(0, m.start() - 60), min(len(t), m.end() + 80)
        a = max(a, t.rfind("\n", 0, m.start()) + 1)  # stay on the keyword's line
        nl = t.find("\n", m.end())
        b = min(b, nl) if nl != -1 else b
        window = t[a:b]
        for r in YEAR_RANGE.finditer(window):
            lo, hi = (int(r.group(1)), int(r.group(2))) if r.group(1) else (int(r.group(3)), int(r.group(4)))
            if 0 <= hi - lo <= 4:
                out.update(range(lo, hi + 1))
        for y in YEAR.finditer(window):
            if NOT_BATCH_YEAR.search(window[max(0, y.start() - 20): y.start()]):
                continue
            out.add(int(y.group(1)))
    return {y for y in out if this_year - 6 <= y <= this_year + 5}


def check(profile: dict, job: dict) -> dict[str, Any]:
    prefs = profile.get("preferences", {})
    ana = job.get("analysis") or {}
    req = extract_requirements(f"{job.get('title', '')}\n{job.get('description', '')}")
    if ana:  # Claude's reading of the JD beats regex
        req.update({
            "min_years": ana.get("min_years_experience", req["min_years"]),
            "max_years": ana.get("max_years_experience", req["max_years"]),
            "grad_years": ana.get("eligible_graduation_years") or req["grad_years"],
            "degrees": ana.get("degree_levels") or req["degrees"],
            "students_only": ana.get("students_only", req["students_only"]),
        })
    reasons: list[str] = []
    hard_fail = soft_fail = False
    my_years = float(profile.get("total_experience_years") or 0)
    title = (job.get("title") or "").lower()

    for kw in prefs.get("exclude_title_keywords", []):
        if kw and re.search(rf"(?<![a-z]){re.escape(kw.lower())}(?![a-z])", title):
            reasons.append(f"Title contains '{kw}' (seniority filter)")
            hard_fail = True
            break

    lvl = TITLE_LEVEL.search(job.get("title") or "")
    if lvl and my_years < 1.5 and not hard_fail:
        reasons.append(f"Title level '{lvl.group(0).strip()}' is above entry level (usually 2+ yrs)")
        hard_fail = True

    mn, mx = req.get("min_years"), req.get("max_years")
    if mn is not None:
        if mn > my_years + 0.75:
            reasons.append(f"Needs {mn:g}+ yrs experience; you have {my_years:g}")
            hard_fail = True
        elif mx is not None and my_years > mx + 1:
            reasons.append(f"Range is {mn:g}-{mx:g} yrs; you have {my_years:g} (may be overqualified)")
            soft_fail = True
        else:
            reasons.append(f"Experience OK ({mn:g}{'-' + format(mx, 'g') if mx else '+'} yrs required)")
    cap = prefs.get("max_required_experience")
    if cap not in (None, "") and mn is not None and mn > float(cap):
        reasons.append(f"Above your max-experience preference ({cap})")
        hard_fail = True

    gy = profile.get("graduation_year")
    if req.get("grad_years") and gy:
        if int(gy) in req["grad_years"]:
            reasons.append(f"Batch {gy} is eligible")
        else:
            reasons.append(f"Eligible batches {', '.join(map(str, req['grad_years']))}; you are {gy}")
            hard_fail = True
    if req.get("students_only") and gy and int(gy) < date.today().year:
        reasons.append(f"For currently enrolled students; you graduated in {gy}")
        hard_fail = True

    if req.get("degrees"):
        mine = max((LEVEL.get(_degree_level(e.get("degree", "")), 0) for e in profile.get("education", [])), default=0)
        need = min(LEVEL[d] for d in req["degrees"] if d in LEVEL)
        title_deg = next((d for d in ("phd", "masters") if DEGREES[d].search(job.get("title") or "")), None)
        if mine and title_deg and mine < LEVEL[title_deg]:
            reasons.append(f"Role is for {title_deg} candidates")
            hard_fail = True
        elif mine and mine < need:
            reasons.append(f"Mentions {req['degrees'][0]} degree; check if equivalent experience accepted")
            soft_fail = True

    locs = _expand_locations(prefs.get("locations", []))
    jl = (job.get("location") or "").lower()
    if locs and jl:
        remote_job = bool(job.get("remote")) or "remote" in jl
        if any(l in jl for l in locs if l != "remote"):
            pass
        elif remote_job and "remote" in locs:
            # Remote roles anchored to a foreign city/region are almost never open to you
            if FOREIGN_RX.search(jl):
                reasons.append(f"Remote but tied to '{job.get('location')}' (region-restricted)")
                hard_fail = True
            elif not re.fullmatch(r"\s*(remote|anywhere|worldwide|global)[\s()a-z-]*", jl):
                reasons.append(f"Remote, listed as '{job.get('location')}': check if open to your country")
                soft_fail = True
        else:
            reasons.append(f"Location '{job.get('location')}' not in your preferred locations")
            hard_fail = True

    text = (job.get("description") or "").lower()
    for kw in prefs.get("must_have_keywords", []):
        if kw and kw.lower() not in text and kw.lower() not in title:
            reasons.append(f"Missing must-have keyword '{kw}'")
            soft_fail = True

    is_intern = bool(re.search(r"\bintern(ship)?s?\b", f"{job.get('title', '')} {job.get('employment_type') or ''} {(job.get('description') or '')[:600]}", re.I))
    current_student = bool(gy) and int(gy) >= date.today().year
    intern_ok = is_intern and current_student and mn is None and not req.get("grad_years") and not hard_fail
    if intern_ok:
        reasons.append(f"Internship, and you're a current student (batch {gy})")
    elif mn is None and not req.get("grad_years") and not hard_fail:
        reasons.append("No explicit experience/batch requirement found: review JD")
    undecided = mn is None and not req.get("grad_years") and not intern_ok
    status = "ineligible" if hard_fail else ("maybe" if soft_fail or undecided else "eligible")
    return {"status": status, "reasons": reasons, "requirements": req}


COUNTRY_CITIES = {
    "india": ["india", "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "chennai", "delhi", "new delhi", "gurgaon", "gurugram", "noida",
              "kolkata", "ahmedabad", "kochi", "cochin", "coimbatore", "trivandrum", "thiruvananthapuram", "jaipur", "indore", "chandigarh",
              "mysore", "mysuru", "nagpur", "visakhapatnam", "vizag", "bhubaneswar", "mangalore", "vadodara", "surat", "lucknow", "karnataka",
              "telangana", "maharashtra", "tamil nadu", "haryana", "kerala", "uttar pradesh", "west bengal", "gujarat", ", in"],
    "usa": ["united states", "usa", ", us", "new york", "san francisco", "seattle", "austin", "boston", "chicago", "los angeles", "remote (us)"],
    "uk": ["united kingdom", "london", ", uk", "england", "manchester", "edinburgh"],
}


FOREIGN_RX = re.compile(
    r"\b(us|usa|u\.s\.|united states|americas?|north america|canada|uk|united kingdom|europe|emea|eu|germany|france|netherlands|ireland|spain|poland|"
    r"singapore|australia|japan|israel|brazil|mexico|latam|new york|san francisco|seattle|austin|boston|chicago|london|berlin|amsterdam|dublin|toronto|"
    r"palo alto|mountain view|sunnyvale|washington)\b|,\s*(ny|ca|wa|tx|ma|il|co|ga|nc|va|nj|pa|fl|or|az|ut|dc|md|mn|oh|mi)\b", re.I)


def _expand_locations(prefs: list[str]) -> list[str]:
    out = []
    for l in prefs:
        l = (l or "").strip().lower()
        if l:
            out += COUNTRY_CITIES.get(l, [l])
    return out


def _degree_level(deg: str) -> str:
    for k in ("phd", "masters", "bachelors"):
        if DEGREES[k].search(deg or ""):
            return k
    return "bachelors" if deg else ""
