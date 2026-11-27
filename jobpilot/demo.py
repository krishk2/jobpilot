"""Public demo mode (JOBPILOT_DEMO=1): a fictional candidate + sample jobs, no secrets, safe for a public URL.

Everything here is made up. It's rebuilt on every start, so visitors can click around freely.
Run it locally:  JOBPILOT_DEMO=1 JOBPILOT_DATA=/tmp/jobpilot-demo python -m jobpilot
"""
from __future__ import annotations

import copy
import os
import re
from datetime import date, timedelta

from . import config, db

DEMO = os.environ.get("JOBPILOT_DEMO") == "1"
REPO_URL = "https://github.com/krishk2/jobpilot"

# Mutating endpoints a demo visitor may call (everything else that writes is refused).
_ALLOWED_WRITES = [
    ("PATCH", re.compile(r"^/api/jobs/[0-9a-f]{16}$")),               # status / deadline (text fields are stripped)
    ("POST", re.compile(r"^/api/jobs/[0-9a-f]{16}/cover-letter$")),  # template letter, no AI key on the server
    ("POST", re.compile(r"^/api/jobs/match-url$")),                  # lookup only, never fetches
    ("POST", re.compile(r"^/api/refresh$")),                         # re-fetch the demo's own public boards (rate-limited)
]


def write_allowed(method: str, path: str) -> bool:
    return any(m == method and rx.match(path) for m, rx in _ALLOWED_WRITES)


def _d(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


Y = date.today().year

PROFILE = {
    "personal": {"first_name": "Aarav", "last_name": "Sharma (demo)", "email": "aarav.demo@example.com", "phone": "+91 90000 00000",
                 "phone_country_code": "+91", "city": "Bengaluru", "state": "Karnataka", "country": "India", "zip": "560001",
                 "linkedin": "https://www.linkedin.com/in/example", "github": "https://github.com/example", "portfolio": "https://example.com"},
    "education": [{"school": "Example Institute of Technology", "degree": "B.Tech", "major": "Computer Science and Engineering",
                   "start_year": str(Y - 3), "end_year": str(Y + 1), "gpa": "8.6", "gpa_scale": "10"}],
    "graduation_year": Y + 1,
    "total_experience_years": 0,
    "experience": [{"company": "Example Analytics", "title": "Backend Intern", "start": f"05/{Y}", "end": f"07/{Y}", "location": "Remote",
                    "bullets": ["Built FastAPI endpoints for a reporting service and cut p95 latency from 900 ms to 300 ms with Redis caching.",
                                "Wrote 60 pytest tests and a GitHub Actions pipeline for the service."]}],
    "projects": [
        {"name": "DocSearch", "tech": ["Python", "FastAPI", "Qdrant", "BM25", "Embeddings", "RAG"], "link": "",
         "bullets": ["Built semantic search over 20k PDFs with embeddings in Qdrant and hybrid retrieval (dense + BM25) to ground LLM answers.",
                     "Shipped it with Docker on a cloud VM; used by 40 classmates for exam prep."]},
        {"name": "AgentDesk", "tech": ["Python", "LangGraph", "PostgreSQL", "LLM"], "link": "",
         "bullets": ["Built LLM agents with tool use that triage support tickets and draft replies with structured outputs."]},
        {"name": "Campus Marketplace", "tech": ["React", "Node.js", "MongoDB"], "link": "",
         "bullets": ["Built a buy/sell marketplace for students with chat and image uploads."]},
    ],
    "skills": ["Python", "FastAPI", "SQL", "PostgreSQL", "Redis", "Docker", "Git", "React", "LLMs", "RAG", "Embeddings", "LangGraph", "DSA"],
    "summary": "Final-year CSE student building Python backends and LLM apps.",
}

JOBS = [
    # (title, company, location, source, posted days ago, deadline days ahead or None, deadline source, status, description)
    ("Software Engineer Intern (6 months, PPO)", "Lumen AI", "Bengaluru / Remote", "linkedin", 2, 9, "extracted", "saved",
     "6-month internship with PPO. Build LLM-powered agents that use tools, semantic search over a jobs index with embeddings, "
     f"and evaluate LLM output quality. Python backends, SQL, Docker. Open to {Y + 1} graduates. Last date to apply: {_d(9)}."),
    ("SDE 1, University Hiring", "Nimbus Cloud", "Hyderabad", "workday", 1, 5, "source", "new",
     f"This role is intended for {Y + 1} and {Y} graduates only. Data structures, algorithms, Java or Python, distributed systems basics."),
    ("Backend Engineer, New Grad", "Kestrel Payments", "Pune", "greenhouse", 4, None, None, "new",
     "Entry-level backend role. 0-1 years of experience. Python, FastAPI, PostgreSQL, Redis, REST APIs, Docker, CI/CD."),
    ("ML Engineer Intern", "Orbit Health", "Bengaluru", "naukri", 3, 14, "extracted", "new",
     f"Internship for students graduating in {Y + 1}. PyTorch, scikit-learn, NLP, model evaluation. Apply by {_d(14)}."),
    ("Full Stack Developer (Fresher)", "Tidewater Tech", "Chennai", "naukri", 6, None, None, "new",
     "Freshers welcome. React, Node.js, MongoDB, REST APIs, Git."),
    ("Associate Software Engineer", "Vertex Retail", "Gurugram", "email", 0, None, None, "new",
     f"Batch {Y + 1}. Java, Spring Boot, SQL, OOP. Hybrid work."),
    ("AI Engineer, Search & Recommendations", "Quill Learning", "Remote", "ashby", 5, None, None, "new",
     "Build recommender systems and semantic search. Python, embeddings, vector databases, information retrieval, LLM evals."),
    ("Software Engineer, Platform", "Harbor Logistics", "Bengaluru", "lever", 8, None, None, "new",
     "Kubernetes, Go, Terraform, AWS. Build internal developer platform."),
    # applied pipeline
    ("Python Developer Intern", "Cobalt Labs", "Remote", "linkedin", 20, -2, "source", "applied",
     "Python, Flask, SQL. Internship for current students."),
    ("SDE Intern", "Meridian Bank Tech", "Mumbai", "workday", 25, -5, "source", "oa",
     "Online assessment: DSA. Java or Python. Students graduating next year."),
    ("Software Engineer, Backend (Intern)", "Pebble Fintech", "Bengaluru", "greenhouse", 30, -10, "source", "interview",
     "Python, Django, PostgreSQL, Redis. 6-month internship."),
    ("Data Engineering Intern", "Atlas Mobility", "Pune", "naukri", 35, -15, "source", "rejected",
     "SQL, Spark, Airflow, Python."),
    # filtered out (visible under "Not eligible")
    ("Software Development Engineer II", "Nimbus Cloud", "Hyderabad", "workday", 2, None, None, "new",
     "3+ years of experience building distributed systems in Java."),
    ("Senior Backend Engineer", "Kestrel Payments", "Pune", "greenhouse", 3, None, None, "new", "5+ years of experience. Go, Kafka."),
    ("Graduate Engineer Trainee", "Granite Infra", "Noida", "naukri", 4, None, None, "new", f"Only {Y - 1} and {Y} pass-outs are eligible."),
    ("Software Engineer", "Northwind Analytics", "San Francisco, CA", "linkedin", 2, None, None, "new", "0-2 years of experience. Python, SQL."),
]

TAILORED = {
    "fit_score": 82, "verdict": "Strong fit: agents and retrieval experience map directly to the role.",
    "strengths": ["DocSearch shows semantic search with embeddings and hybrid retrieval, which is the core of the role.",
                  "AgentDesk shows LLM agents with tool use and structured outputs.", "Shipped work with Docker and tests."],
    "gaps": ["No recommender or ranking system built end to end.", "No measured LLM evals (only manual testing)."],
    "missing_keywords": ["recommender systems", "llm evaluation", "personalization"],
    "ats_tips": ["Name 'tool use' and 'structured outputs' explicitly in AgentDesk.", "Lead with DocSearch; move Campus Marketplace last."],
    "projects": [
        {"name": "DocSearch", "relevance": 95, "reason": "Semantic search + RAG is exactly the 'search over a jobs index' work.",
         "tailored_bullets": ["Built semantic search over 20k documents with embeddings in Qdrant and hybrid retrieval (dense + BM25), grounding LLM answers in retrieved text.",
                              "Shipped it with Docker; used by 40 classmates for exam prep."]},
        {"name": "AgentDesk", "relevance": 88, "reason": "Agents with tools and structured outputs are what they screen for.",
         "tailored_bullets": ["Built LangGraph agents that call tools to triage support tickets and return structured JSON drafts.",
                              "Evaluated draft quality on [N] sample tickets; [X%] needed no edits."]},
        {"name": "Campus Marketplace", "relevance": 30, "reason": "Full-stack, but not LLM or search.", "tailored_bullets": []},
    ],
    "tailored_summary": "Final-year CSE student building LLM agents and semantic search in Python; shipped retrieval and agent projects with Docker and tests.",
    "skills_to_highlight": ["Python", "LLM agents", "tool use", "structured outputs", "embeddings", "semantic search", "RAG", "FastAPI", "SQL", "Docker"],
}

RESEARCH = {
    "markdown": "## Salary range\n- Sample data: this demo doesn't call any AI service.\n- With a Claude key, this section summarizes Reddit, Glassdoor, AmbitionBox and Levels.fyi with cited sources.\n\n"
                "## Hiring process & interview rounds\n- Example: online assessment → 2 technical rounds → founder chat.\n\n"
                "## Tips from people who got in\n- Example: bring a live project and be ready to walk through its design.\n\n"
                "## Red flags / things to know\n- Example: check internship duration against your college calendar.",
    "sources": [], "at": None,
}

CONTACTS = [
    ("Riya Kapoor (demo)", "Lumen AI", "Software Engineer"), ("Dev Nair (demo)", "Nimbus Cloud", "Technical Recruiter"),
    ("Meera Iyer (demo)", "Kestrel Payments", "Engineering Manager"), ("Kabir Singh (demo)", "Pebble Fintech", "SDE 2"),
]


def seed() -> None:
    """Fresh demo data on every start."""
    from . import sources
    from .util import job_id, now_iso

    db.execute("DELETE FROM jobs")
    db.execute("DELETE FROM contacts")
    db.execute("DELETE FROM runs")
    db.execute("DELETE FROM skipped")

    profile = copy.deepcopy(config.DEFAULT_PROFILE)
    profile.update(copy.deepcopy(PROFILE))
    profile["personal"] = {**config.DEFAULT_PROFILE["personal"], **PROFILE["personal"]}
    config.save("profile", profile)
    src = copy.deepcopy(config.DEFAULT_SOURCES)
    src.update(greenhouse=["databricks"], lever=[], ashby=["ramp"], smartrecruiters=[], workday=[], keka=[])
    src["search"]["enabled"] = False
    config.save("sources", src)
    settings = copy.deepcopy(config.DEFAULT_SETTINGS)
    settings.update(auto_refresh=False, email_enabled=False, ai_screen_on_fetch=False)
    config.save("settings", settings)

    for i, (title, company, loc, source, ago, dl, dl_src, status, desc) in enumerate(JOBS):
        job = {"id": job_id("demo", str(i)), "source": source, "company": company, "title": title, "location": loc,
               "url": None, "apply_url": None, "description": desc, "posted_at": _d(-ago),
               "deadline": _d(dl) if dl is not None else None, "deadline_source": dl_src, "status": status,
               "employment_type": "Internship" if "intern" in title.lower() else "Full-time", "remote": int("remote" in loc.lower())}
        sources.enrich(job, profile, settings)
        if status in ("applied", "oa", "interview", "offer", "rejected"):
            job["applied_at"] = _d(-ago + 1) + "T10:00:00+00:00"
        job["is_new"] = int(ago <= 2 and status == "new")
        if i == 0:
            job["tailored"] = TAILORED
            job["research"] = {**RESEARCH, "at": now_iso()}
            job["notes"] = "Demo note: referral asked via Riya on LinkedIn."
        db.upsert_job(job)
        if i == 0:
            db.update_job(job["id"], is_new=1)
    for name, company, pos in CONTACTS:
        db.execute("INSERT INTO contacts (name, company, position, url, email, source, status, created_at) VALUES (?,?,?,?,?,?,?,?)",
                   (name, company, pos, "https://www.linkedin.com/in/example", "", "linkedin", "to_contact", now_iso()))



def showcase_id() -> str:
    from .util import job_id
    return job_id("demo", "0")
