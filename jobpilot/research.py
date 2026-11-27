"""One-click research links for a job (always available, no API key needed)."""
from __future__ import annotations

from urllib.parse import quote_plus


def links(job: dict, profile: dict | None = None) -> list[dict[str, str]]:
    c, t = (job.get("company") or "").strip(), (job.get("title") or "").strip()
    q = quote_plus
    role = " ".join(w for w in t.split() if w.lower() not in ("i", "ii", "iii", "-", "–"))[:60]
    school = ""
    if profile and profile.get("education"):
        school = profile["education"][0].get("school", "")
    out = [
        ("Reddit: salary", f"https://www.reddit.com/search/?q={q(f'{c} salary {role}')}&sort=relevance&t=all", "salary"),
        ("Reddit: interview experience", f"https://www.reddit.com/search/?q={q(f'{c} interview experience')}&sort=new", "tips"),
        ("Google → Reddit threads", f"https://www.google.com/search?q={q(f'site:reddit.com {c} {role} interview OR salary OR offer')}", "tips"),
        ("Levels.fyi", f"https://www.levels.fyi/companies/{q(c.lower().replace(' ', '-'))}/salaries", "salary"),
        ("Glassdoor salaries & interviews", f"https://www.glassdoor.co.in/Search/results.htm?keyword={q(c)}", "salary"),
        ("AmbitionBox (India)", f"https://www.ambitionbox.com/search?CompanyName={q(c)}", "salary"),
        ("LeetCode Discuss: interview Qs", f"https://leetcode.com/discuss/search/?q={q(c)}", "tips"),
        ("Blind", f"https://www.teamblind.com/search/{q(c)}", "tips"),
        ("GeeksforGeeks interview experiences", f"https://www.google.com/search?q={q(f'site:geeksforgeeks.org {c} interview experience')}", "tips"),
        ("LinkedIn: people who got this role", f"https://www.linkedin.com/search/results/people/?keywords={q(f'{role} {c}')}", "people"),
    ]
    if school:
        out.append(("LinkedIn: alumni at company", f"https://www.linkedin.com/search/results/people/?keywords={q(f'{c} {school}')}", "people"))
    return [{"label": l, "url": u, "kind": k} for l, u, k in out]
